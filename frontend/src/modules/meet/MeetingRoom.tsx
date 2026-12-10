/**
 * Lead Orbit Meet: a 1:1 browser video call. The two browsers send audio and video straight to each other (WebRTC);
 * Lead Orbit only relays the set-up messages over a WebSocket, and Cloudflare's TURN relay carries calls that can't
 * connect directly. Used by the public guest page (/m/:token) and the host's room in the app.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Circle, Mic, MicOff, MessageSquare, MonitorUp, PhoneOff, Send, Video, VideoOff, Wifi, WifiOff } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

export interface JoinResult {
  participant_id: string
  role: 'host' | 'guest'
  name: string
  token: string
  ws_path: string
  ice_servers: RTCIceServer[]
  meeting: { id: string; title: string; scheduled_start: string | null; scheduled_end: string | null; status: string }
}

interface Peer {
  id: string
  role: string
  name: string
}

interface ChatLine {
  from: string
  name: string
  text: string
  at: string
  mine: boolean
}

type Phase = 'lobby' | 'joining' | 'in-call' | 'left' | 'full' | 'ended' | 'error'
type RecState = 'off' | 'pending' | 'on' | 'declined'
const PIECE_MS = 60_000

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

export function MeetingRoom({
  title,
  subtitle,
  defaultName,
  askName,
  join,
  canRecord = false,
}: {
  title: string
  subtitle?: string
  defaultName: string
  askName: boolean
  join: (name: string) => Promise<JoinResult>
  /** The host can ask to record (audio, with everyone's consent) for AI notes. */
  canRecord?: boolean
}) {
  const [phase, setPhase] = useState<Phase>('lobby')
  const [error, setError] = useState('')
  const [name, setName] = useState(defaultName)
  const [micOn, setMicOn] = useState(true)
  const [camOn, setCamOn] = useState(true)
  const [audioOnly, setAudioOnly] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [peer, setPeer] = useState<Peer | null>(null)
  const [peerState, setPeerState] = useState({ audio: true, video: true, screen: false })
  const [connected, setConnected] = useState(false)
  const [quality, setQuality] = useState<'good' | 'weak' | 'relay' | null>(null)
  const [chat, setChat] = useState<ChatLine[]>([])
  const [chatOpen, setChatOpen] = useState(false)
  const [unread, setUnread] = useState(0)
  const [draft, setDraft] = useState('')
  const [elapsed, setElapsed] = useState(0)
  const [meetingEnd, setMeetingEnd] = useState<number | null>(null)
  const [rec, setRec] = useState<RecState>('off')
  const [recBy, setRecBy] = useState('')
  const [myConsent, setMyConsent] = useState<'granted' | 'declined' | null>(null)

  const localVideo = useRef<HTMLVideoElement>(null)
  const remoteVideo = useRef<HTMLVideoElement>(null)
  const local = useRef<MediaStream | null>(null)
  const screen = useRef<MediaStream | null>(null)
  const pc = useRef<RTCPeerConnection | null>(null)
  const ws = useRef<WebSocket | null>(null)
  const me = useRef<JoinResult | null>(null)
  const peerRef = useRef<Peer | null>(null)
  const pending = useRef<RTCIceCandidateInit[]>([])
  const leaving = useRef(false)
  const startedAt = useRef<number | null>(null)
  const timers = useRef<number[]>([])
  const chatOpenRef = useRef(false)
  chatOpenRef.current = chatOpen
  const phaseRef = useRef<Phase>('lobby')
  phaseRef.current = phase

  // ------------------------------------------------------------ camera and microphone

  const startMedia = useCallback(async (video: boolean) => {
    local.current?.getTracks().forEach((t) => t.stop())
    try {
      local.current = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: video ? { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 24 } } : false,
      })
    } catch {
      try {
        local.current = await navigator.mediaDevices.getUserMedia({ audio: true, video: false })
        setCamOn(false)
      } catch {
        local.current = new MediaStream()
        setMicOn(false)
        setCamOn(false)
        setError('Allow camera and microphone access in your browser to be seen and heard.')
      }
    }
    if (localVideo.current) localVideo.current.srcObject = local.current
  }, [])

  useEffect(() => {
    void startMedia(true)
    return () => {
      leaving.current = true
      local.current?.getTracks().forEach((t) => t.stop())
      screen.current?.getTracks().forEach((t) => t.stop())
      pc.current?.close()
      ws.current?.close()
      timers.current.forEach((t) => window.clearInterval(t))
    }
  }, [startMedia])

  // ------------------------------------------------------------ signalling

  const send = (msg: object) => {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify(msg))
  }

  const sendState = () => send({ type: 'state', audio: micOn, video: camOn && !audioOnly, screen: sharing })

  const newPeerConnection = useCallback((peerId: string) => {
    pc.current?.close()
    pending.current = []
    const conn = new RTCPeerConnection({ iceServers: me.current?.ice_servers ?? [] })
    pc.current = conn
    local.current?.getTracks().forEach((t) => conn.addTrack(t, local.current!))
    const shared = screen.current?.getVideoTracks()[0]
    if (shared) {
      const sender = conn.getSenders().find((s) => s.track?.kind === 'video')
      if (sender) void sender.replaceTrack(shared)
      else conn.addTrack(shared, screen.current!)
    }
    conn.onicecandidate = (e) => {
      if (e.candidate) send({ type: 'signal', to: peerId, data: { candidate: e.candidate.toJSON() } })
    }
    conn.ontrack = (e) => {
      if (remoteVideo.current && e.streams[0]) remoteVideo.current.srcObject = e.streams[0]
    }
    conn.onconnectionstatechange = () => {
      const s = conn.connectionState
      setConnected(s === 'connected')
      if (s === 'connected' && startedAt.current === null) startedAt.current = Date.now()
      if (s === 'failed' && me.current?.role === 'host' && peerRef.current) {
        // The host starts the call again (new routes, through the relay if direct ones stopped working).
        void callRef.current?.(peerRef.current)
      }
    }
    return conn
  }, [])

  const call = useCallback(
    async (target: Peer) => {
      const conn = newPeerConnection(target.id)
      const offer = await conn.createOffer()
      await conn.setLocalDescription(offer)
      send({ type: 'signal', to: target.id, data: { description: conn.localDescription } })
    },
    [newPeerConnection],
  )

  const callRef = useRef(call)
  callRef.current = call

  const onSignal = useCallback(
    async (from: string, data: { description?: RTCSessionDescriptionInit; candidate?: RTCIceCandidateInit }) => {
      if (data.description) {
        let conn = pc.current
        if (data.description.type === 'offer') {
          conn = newPeerConnection(from) // every offer starts a fresh connection (a rejoin or a restart)
          await conn.setRemoteDescription(data.description)
          const answer = await conn.createAnswer()
          await conn.setLocalDescription(answer)
          send({ type: 'signal', to: from, data: { description: conn.localDescription } })
        } else if (conn) {
          await conn.setRemoteDescription(data.description)
        }
        for (const c of pending.current.splice(0)) await conn?.addIceCandidate(c).catch(() => undefined)
      } else if (data.candidate) {
        if (pc.current?.remoteDescription) await pc.current.addIceCandidate(data.candidate).catch(() => undefined)
        else pending.current.push(data.candidate)
      }
    },
    [newPeerConnection],
  )

  const connect = useCallback(() => {
    const j = me.current
    if (!j) return
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const sock = new WebSocket(`${proto}://${window.location.host}${j.ws_path}?token=${encodeURIComponent(j.token)}`)
    ws.current = sock
    sock.onmessage = (ev) => {
      const msg = JSON.parse(ev.data)
      switch (msg.type) {
        case 'welcome': {
          setPhase('in-call')
          setRec(msg.recording ?? 'off')
          const p = (msg.peers as Peer[])[0] ?? null
          peerRef.current = p
          setPeer(p)
          break
        }
        case 'peer-joined':
          peerRef.current = msg.peer
          setPeer(msg.peer)
          void call(msg.peer)
          break
        case 'peer-left':
          peerRef.current = null
          setPeer(null)
          setConnected(false)
          pc.current?.close()
          pc.current = null
          if (remoteVideo.current) remoteVideo.current.srcObject = null
          break
        case 'signal':
          void onSignal(msg.from, msg.data)
          break
        case 'state':
          setPeerState({ audio: msg.audio, video: msg.video, screen: msg.screen })
          break
        case 'recording':
          setRec(msg.state)
          if (msg.by) setRecBy(msg.by)
          if (msg.state === 'off' || msg.state === 'declined') setMyConsent((c) => (c === 'declined' ? null : c))
          break
        case 'chat':
          setChat((c) => [...c, { from: msg.from, name: msg.name, text: msg.text, at: msg.at, mine: msg.from === j.participant_id }])
          if (!chatOpenRef.current && msg.from !== j.participant_id) setUnread((n) => n + 1)
          break
        case 'full':
          leaving.current = true
          setPhase('full')
          break
        case 'ended':
          leaving.current = true
          setPhase('ended')
          break
      }
    }
    sock.onopen = () => sendState()
    sock.onclose = () => {
      if (!leaving.current) window.setTimeout(connect, 1500) // reconnect; the other side re-offers
    }
  }, [call, onSignal])

  // ------------------------------------------------------------ joining and timers

  const doJoin = async () => {
    setPhase('joining')
    setError('')
    leaving.current = false
    try {
      const j = await join(name.trim())
      me.current = j
      if (j.meeting.scheduled_end) setMeetingEnd(new Date(j.meeting.scheduled_end).getTime())
      connect()
      window.setTimeout(() => {
        if (phaseRef.current === 'joining') {
          leaving.current = true
          ws.current?.close()
          setPhase('error')
          setError("Couldn't reach the meeting. Check your connection and try again.")
        }
      }, 15_000)
      timers.current.push(window.setInterval(() => send({ type: 'ping' }), 25_000))
      timers.current.push(window.setInterval(() => setElapsed(startedAt.current ? (Date.now() - startedAt.current) / 1000 : 0), 1000))
      timers.current.push(window.setInterval(() => void reportConnection(), 10_000))
    } catch (e) {
      setPhase('error')
      setError(e instanceof Error ? e.message : 'Could not join the meeting')
    }
  }

  /** How this browser reached the other one (direct or through the relay): Lead Orbit uses it to size the relay. */
  const reported = useRef('')
  const reportConnection = async () => {
    const conn = pc.current
    if (!conn || conn.connectionState !== 'connected') return
    const stats = await conn.getStats()
    let pair: RTCIceCandidatePairStats | undefined
    stats.forEach((s) => {
      if (s.type === 'transport' && (s as RTCTransportStats).selectedCandidatePairId) pair = stats.get((s as RTCTransportStats).selectedCandidatePairId!)
    })
    if (!pair) stats.forEach((s) => s.type === 'candidate-pair' && (s as RTCIceCandidatePairStats).nominated && (pair = s as RTCIceCandidatePairStats))
    if (!pair) return
    const localCand = stats.get(pair.localCandidateId) as Record<string, unknown> | undefined
    const remoteCand = stats.get(pair.remoteCandidateId) as Record<string, unknown> | undefined
    const rtt = pair.currentRoundTripTime ? Math.round(pair.currentRoundTripTime * 1000) : undefined
    const type = String(localCand?.candidateType ?? '')
    const network = (navigator as Navigator & { connection?: { type?: string; effectiveType?: string } }).connection
    const report = {
      type,
      remote_type: String(remoteCand?.candidateType ?? ''),
      protocol: String(localCand?.protocol ?? ''),
      relay_protocol: String(localCand?.relayProtocol ?? ''),
      rtt_ms: rtt,
      network: network?.type ?? network?.effectiveType ?? undefined,
    }
    setQuality(type === 'relay' || report.remote_type === 'relay' ? 'relay' : rtt && rtt > 400 ? 'weak' : 'good')
    const key = `${report.type}/${report.remote_type}/${report.protocol}`
    if (key !== reported.current) {
      reported.current = key
      send({ type: 'stats', connection: { ...report, type: report.type === 'relay' || report.remote_type === 'relay' ? 'relay' : report.type } })
    }
  }

  // The lobby and the call have their own <video> for the local camera: attach it to whichever is shown.
  useEffect(() => {
    if (localVideo.current && local.current) localVideo.current.srcObject = local.current
  }, [phase])

  // ------------------------------------------------------------ recording (own microphone only, with consent)

  const recorder = useRef<MediaRecorder | null>(null)
  const pieceSeq = useRef(0)
  const recording = rec === 'on' && myConsent === 'granted' && phase === 'in-call'

  const upload = (blob: Blob, startedAt: number, ms: number) => {
    const j = me.current
    if (!j || blob.size === 0) return
    // Offsets count from the meeting's start, so both people's pieces line up in the transcript.
    const base = j.meeting.scheduled_start ? new Date(j.meeting.scheduled_start).getTime() : 0
    const qs = new URLSearchParams({ token: j.token, seq: String(pieceSeq.current++), offset_ms: String(Math.max(0, startedAt - base)), duration_ms: String(Math.round(ms)) })
    void fetch(`/api/v1/public/meet/recording?${qs}`, { method: 'POST', body: blob, headers: { 'Content-Type': 'audio/webm' }, keepalive: blob.size < 60_000 }).catch(() => undefined)
  }

  useEffect(() => {
    if (!recording || typeof MediaRecorder === 'undefined') return
    const tracks = local.current?.getAudioTracks() ?? []
    if (!tracks.length) return
    const stream = new MediaStream(tracks)
    const type = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
    let stopped = false
    // Each piece is its own complete file (stop and start again every minute), so each can be transcribed alone.
    const piece = () => {
      if (stopped) return
      const r = new MediaRecorder(stream, { mimeType: type || undefined, audioBitsPerSecond: 24_000 })
      const startedAt = Date.now()
      const chunks: Blob[] = []
      r.ondataavailable = (e) => e.data.size && chunks.push(e.data)
      r.onstop = () => {
        upload(new Blob(chunks, { type: 'audio/webm' }), startedAt, Date.now() - startedAt)
        if (!stopped) piece()
      }
      recorder.current = r
      r.start()
      window.setTimeout(() => r.state === 'recording' && r.stop(), PIECE_MS)
    }
    piece()
    return () => {
      stopped = true
      if (recorder.current?.state === 'recording') recorder.current.stop()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recording])

  const askToRecord = () => {
    setMyConsent('granted')
    send({ type: 'record', on: true })
  }
  const stopRecording = () => send({ type: 'record', on: false })
  const answerConsent = (granted: boolean) => {
    setMyConsent(granted ? 'granted' : 'declined')
    send({ type: 'consent', granted })
  }

  // ------------------------------------------------------------ controls

  useEffect(() => {
    sendState()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [micOn, camOn, audioOnly, sharing])

  const toggleMic = () => {
    const on = !micOn
    local.current?.getAudioTracks().forEach((t) => (t.enabled = on))
    setMicOn(on)
  }
  const toggleCam = () => {
    const on = !camOn
    local.current?.getVideoTracks().forEach((t) => (t.enabled = on))
    setCamOn(on)
  }
  const toggleAudioOnly = async () => {
    const next = !audioOnly
    setAudioOnly(next)
    const sender = pc.current?.getSenders().find((s) => s.track?.kind === 'video' || s.track === null)
    if (next) {
      local.current?.getVideoTracks().forEach((t) => t.stop())
      if (sender && !sharing) await sender.replaceTrack(null)
    } else {
      const cam = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } } }).catch(() => null)
      const track = cam?.getVideoTracks()[0]
      if (track && local.current) {
        local.current.getVideoTracks().forEach((t) => local.current!.removeTrack(t))
        local.current.addTrack(track)
        if (localVideo.current) localVideo.current.srcObject = local.current
        if (sender && !sharing) await sender.replaceTrack(track)
        setCamOn(true)
      }
    }
  }
  const toggleShare = async () => {
    const sender = pc.current?.getSenders().find((s) => s.track?.kind === 'video' || s.track === null)
    if (sharing) {
      screen.current?.getTracks().forEach((t) => t.stop())
      screen.current = null
      setSharing(false)
      await sender?.replaceTrack(audioOnly ? null : local.current?.getVideoTracks()[0] ?? null)
      return
    }
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false })
      screen.current = s
      const track = s.getVideoTracks()[0]
      track.onended = () => void toggleShareOff()
      if (sender) await sender.replaceTrack(track)
      setSharing(true)
    } catch {
      /* cancelled */
    }
  }
  const toggleShareOff = async () => {
    const sender = pc.current?.getSenders().find((s) => s.track?.kind === 'video')
    screen.current = null
    setSharing(false)
    await sender?.replaceTrack(local.current?.getVideoTracks()[0] ?? null)
  }
  const leave = () => {
    if (recorder.current?.state === 'recording') recorder.current.stop()
    leaving.current = true
    pc.current?.close()
    ws.current?.close()
    local.current?.getTracks().forEach((t) => t.stop())
    screen.current?.getTracks().forEach((t) => t.stop())
    setPhase('left')
  }
  const sendChat = () => {
    const text = draft.trim()
    if (!text) return
    send({ type: 'chat', text })
    setDraft('')
  }

  // ------------------------------------------------------------ screens

  if (phase === 'left' || phase === 'full' || phase === 'ended') {
    const msg = phase === 'left' ? 'You left the meeting.' : phase === 'full' ? 'This meeting already has two people in it.' : 'The host ended the meeting.'
    return (
      <Centered>
        <h1 className="text-xl font-semibold">{msg}</h1>
        {phase === 'left' && (
          <Button className="mt-4" onClick={() => window.location.reload()}>
            Rejoin
          </Button>
        )}
      </Centered>
    )
  }

  if (phase === 'lobby' || phase === 'joining' || phase === 'error') {
    return (
      <Centered>
        <h1 className="text-xl font-semibold">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>}
        <div className="relative mt-5 aspect-video w-full max-w-lg overflow-hidden rounded-xl bg-neutral-900">
          <video ref={localVideo} autoPlay playsInline muted className={cn('size-full -scale-x-100 object-cover', !camOn && 'invisible')} />
          {!camOn && <div className="absolute inset-0 grid place-items-center text-sm text-neutral-300">Camera off</div>}
          <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 gap-2">
            <RoundButton on={micOn} onClick={toggleMic} label={micOn ? 'Mute' : 'Unmute'}>
              {micOn ? <Mic /> : <MicOff />}
            </RoundButton>
            <RoundButton on={camOn} onClick={toggleCam} label={camOn ? 'Turn camera off' : 'Turn camera on'}>
              {camOn ? <Video /> : <VideoOff />}
            </RoundButton>
          </div>
        </div>
        {error && <p className="mt-3 text-sm text-danger-strong">{error}</p>}
        <div className="mt-5 flex w-full max-w-lg flex-col gap-3 sm:flex-row">
          {askName && (
            <input
              aria-label="Your name"
              className="h-10 flex-1 rounded-md border bg-background px-3 text-sm"
              placeholder="Your name"
              value={name}
              maxLength={160}
              onChange={(e) => setName(e.target.value)}
            />
          )}
          <Button className="h-10 flex-1" loading={phase === 'joining'} onClick={() => void doJoin()} disabled={askName && !name.trim()} data-testid="meet-join">
            Join now
          </Button>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">Works in your browser: nothing to install. Your call goes straight to the other person.</p>
      </Centered>
    )
  }

  const remaining = meetingEnd ? Math.round((meetingEnd - Date.now()) / 1000) : null
  return (
    <div className="flex h-dvh flex-col bg-neutral-950 text-white">
      <header className="flex items-center gap-3 px-4 py-2 text-sm">
        <span className="truncate font-medium">{title}</span>
        <span className="ml-auto flex items-center gap-3 text-neutral-300">
          {connected && <span>{fmt(elapsed)}</span>}
          {remaining !== null && remaining < 300 && remaining > -3600 && (
            <span className={cn(remaining < 0 ? 'text-red-300' : 'text-amber-300')}>{remaining >= 0 ? `${Math.ceil(remaining / 60)} min left` : 'Over time'}</span>
          )}
          {quality && (
            <span title={quality === 'relay' ? 'Connected through a relay' : quality === 'weak' ? 'Weak connection' : 'Good connection'}>
              {quality === 'weak' ? <WifiOff className="size-4 text-amber-300" /> : <Wifi className="size-4" />}
            </span>
          )}
        </span>
      </header>
      {rec !== 'off' && (
        <div className={cn('px-4 py-1.5 text-center text-xs', rec === 'on' ? 'bg-red-600/90' : rec === 'declined' ? 'bg-neutral-800' : 'bg-amber-600/90')} role="status">
          {rec === 'on'
            ? '● Recording audio for meeting notes. Everyone agreed.'
            : rec === 'pending'
              ? 'Asking everyone to agree to recording. Nothing is recorded until they do.'
              : `Not recorded: ${recBy || 'someone'} said no.`}
        </div>
      )}
      {rec === 'pending' && myConsent !== 'granted' && myConsent !== 'declined' && (
        <div className="fixed inset-0 z-10 grid place-items-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="consent-title">
          <div className="w-full max-w-sm rounded-xl bg-neutral-900 p-5 text-sm">
            <h2 id="consent-title" className="text-base font-semibold">
              {recBy ? `${recBy} wants to record this meeting` : 'Record this meeting?'}
            </h2>
            <p className="mt-2 text-neutral-300">
              Only audio is recorded, to write meeting notes with AI. Nothing is recorded unless everyone agrees. The audio is deleted after a few weeks.
            </p>
            <div className="mt-4 flex gap-2">
              <Button variant="outline" className="flex-1 text-black" onClick={() => answerConsent(false)} data-testid="consent-decline">
                Don&apos;t record
              </Button>
              <Button className="flex-1" onClick={() => answerConsent(true)} data-testid="consent-accept">
                I agree
              </Button>
            </div>
          </div>
        </div>
      )}
      <main className="relative flex min-h-0 flex-1">
        <div className="relative m-2 flex-1 overflow-hidden rounded-xl bg-neutral-900">
          <video ref={remoteVideo} autoPlay playsInline className={cn('size-full object-contain', (!peer || !connected || (!peerState.video && !peerState.screen)) && 'invisible')} />
          <div className="absolute inset-0 grid place-items-center text-center text-neutral-300">
            {!peer ? (
              <p>Waiting for the other person to join…</p>
            ) : !connected ? (
              <p>Connecting to {peer.name}…</p>
            ) : !peerState.video && !peerState.screen ? (
              <div>
                <div className="mx-auto grid size-20 place-items-center rounded-full bg-neutral-700 text-2xl">{peer.name.slice(0, 1).toUpperCase()}</div>
                <p className="mt-2">{peer.name}</p>
              </div>
            ) : null}
          </div>
          {peer && connected && (
            <span className="absolute bottom-3 left-3 flex items-center gap-1 rounded bg-black/50 px-2 py-0.5 text-xs">
              {!peerState.audio && <MicOff className="size-3" />} {peer.name}
            </span>
          )}
          <div className="absolute right-3 top-3 aspect-video w-32 overflow-hidden rounded-lg border border-white/20 bg-neutral-800 sm:w-48">
            <video ref={localVideo} autoPlay playsInline muted className={cn('size-full -scale-x-100 object-cover', (!camOn || audioOnly) && 'invisible')} />
          </div>
        </div>
        {chatOpen && (
          <aside className="m-2 ml-0 flex w-72 flex-col rounded-xl bg-neutral-900">
            <div className="flex-1 space-y-2 overflow-y-auto p-3 text-sm">
              {chat.length === 0 && <p className="text-neutral-400">Messages are seen only by people in the call.</p>}
              {chat.map((c, i) => (
                <div key={i} className={cn('rounded-lg px-3 py-2', c.mine ? 'ml-6 bg-primary/40' : 'mr-6 bg-neutral-800')}>
                  {!c.mine && <div className="text-xs text-neutral-400">{c.name}</div>}
                  <div className="whitespace-pre-wrap break-words">{c.text}</div>
                </div>
              ))}
            </div>
            <form
              className="flex gap-2 border-t border-white/10 p-2"
              onSubmit={(e) => {
                e.preventDefault()
                sendChat()
              }}
            >
              <input aria-label="Message" className="h-9 flex-1 rounded-md bg-neutral-800 px-2 text-sm" value={draft} maxLength={2000} onChange={(e) => setDraft(e.target.value)} />
              <Button type="submit" size="icon" aria-label="Send">
                <Send />
              </Button>
            </form>
          </aside>
        )}
      </main>
      <footer className="flex flex-wrap items-center justify-center gap-2 p-3">
        <RoundButton on={micOn} onClick={toggleMic} label={micOn ? 'Mute' : 'Unmute'}>
          {micOn ? <Mic /> : <MicOff />}
        </RoundButton>
        <RoundButton on={camOn && !audioOnly} onClick={toggleCam} label={camOn ? 'Turn camera off' : 'Turn camera on'} disabled={audioOnly}>
          {camOn && !audioOnly ? <Video /> : <VideoOff />}
        </RoundButton>
        {canRecord && (
          <button
            type="button"
            onClick={rec === 'on' || rec === 'pending' ? stopRecording : askToRecord}
            disabled={!peer}
            title={!peer ? 'Recording starts once the other person is here' : undefined}
            className={cn('flex h-11 items-center gap-1.5 rounded-full px-4 text-xs', rec === 'on' ? 'bg-red-600' : 'bg-neutral-800', !peer && 'opacity-50')}
            data-testid="meet-record"
          >
            <Circle className={cn('size-3', rec === 'on' && 'fill-current')} /> {rec === 'on' || rec === 'pending' ? 'Stop recording' : 'Record'}
          </button>
        )}
        <RoundButton on onClick={() => void toggleShare()} label={sharing ? 'Stop sharing' : 'Share your screen'} highlight={sharing}>
          <MonitorUp />
        </RoundButton>
        <button type="button" onClick={() => void toggleAudioOnly()} className={cn('h-11 rounded-full px-4 text-xs', audioOnly ? 'bg-amber-500 text-black' : 'bg-neutral-800')}>
          {audioOnly ? 'Audio only: on' : 'Audio only'}
        </button>
        <RoundButton
          on
          onClick={() => {
            setChatOpen(!chatOpen)
            setUnread(0)
          }}
          label="Chat"
          highlight={chatOpen}
        >
          <span className="relative">
            <MessageSquare />
            {unread > 0 && <span className="absolute -right-2 -top-2 rounded-full bg-red-500 px-1 text-[10px]">{unread}</span>}
          </span>
        </RoundButton>
        <button type="button" onClick={leave} aria-label="Leave" className="grid h-11 w-14 place-items-center rounded-full bg-red-600 hover:bg-red-500" data-testid="meet-leave">
          <PhoneOff className="size-5" />
        </button>
      </footer>
    </div>
  )
}

function RoundButton({ on, onClick, label, children, disabled, highlight }: { on: boolean; onClick: () => void; label: string; children: React.ReactNode; disabled?: boolean; highlight?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={cn(
        'grid size-11 place-items-center rounded-full transition [&_svg]:size-5',
        highlight ? 'bg-primary text-primary-foreground' : on ? 'bg-neutral-800 text-white hover:bg-neutral-700' : 'bg-red-600 text-white hover:bg-red-500',
        disabled && 'opacity-50',
      )}
    >
      {children}
    </button>
  )
}

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="flex min-h-dvh flex-col items-center justify-center bg-background p-6 text-center">{children}</div>
}
