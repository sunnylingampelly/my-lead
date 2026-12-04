import { useEffect, useRef, useState } from 'react'
import { Hash, Mic, Pause, Play, Volume2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { ScriptStepView } from '@/types/voice'
import { formatDuration } from './format'

const hasSpeech = () => typeof window !== 'undefined' && 'speechSynthesis' in window

/** Plays a call script in the browser: spoken steps with the browser's voice, recordings as audio. */
function useScriptPlayer(steps: ScriptStepView[], language: string | undefined) {
  const [playing, setPlaying] = useState<number | null>(null)
  const cancelled = useRef(false)
  const audio = useRef<HTMLAudioElement | null>(null)
  const stop = () => {
    cancelled.current = true
    if (hasSpeech()) window.speechSynthesis.cancel()
    audio.current?.pause()
    setPlaying(null)
  }
  useEffect(() => stop, [])
  const play = async () => {
    cancelled.current = false
    for (let i = 0; i < steps.length; i++) {
      if (cancelled.current) return
      const s = steps[i]!
      setPlaying(i)
      await new Promise<void>((resolve) => {
        if (s.kind === 'play' && s.url) {
          const a = new Audio(s.url)
          audio.current = a
          a.onended = () => resolve()
          a.onerror = () => resolve()
          a.play().catch(() => resolve())
        } else if (s.text && hasSpeech()) {
          const u = new SpeechSynthesisUtterance(s.text)
          if (language) u.lang = language
          u.onend = () => resolve()
          u.onerror = () => resolve()
          window.speechSynthesis.speak(u)
        } else resolve()
      })
    }
    setPlaying(null)
  }
  return { playing, play, stop }
}

export function ScriptPreview({ steps, language, seconds, label }: { steps: ScriptStepView[]; language?: string; seconds?: number; label?: string | null }) {
  const { playing, play, stop } = useScriptPlayer(steps, language)
  if (!steps.length) return <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">Choose a message to see what callers will hear.</p>
  return (
    <div className="overflow-hidden rounded-xl border bg-card" data-testid="script-preview">
      <div className="flex items-center gap-3 border-b bg-muted/40 px-4 py-3">
        <Button size="sm" variant={playing === null ? 'default' : 'outline'} onClick={() => (playing === null ? play() : stop())}>
          {playing === null ? <Play /> : <Pause />} {playing === null ? 'Listen' : 'Stop'}
        </Button>
        <div className="min-w-0 flex-1 text-xs text-muted-foreground">
          {label ?? 'Sample contact'} · about {formatDuration(seconds)}
          <span className="block">Preview uses your browser’s voice. The phone network voice will sound different.</span>
        </div>
      </div>
      <ol className="divide-y">
        {steps.map((s, i) => (
          <li key={i} className={cn('flex gap-3 px-4 py-3 text-sm transition', playing === i && 'bg-accent/50')}>
            <span className={cn('mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full', s.kind === 'keypress' ? 'bg-warning-soft text-warning-strong' : 'bg-muted text-muted-foreground')}>
              {s.kind === 'play' ? <Volume2 className="size-3.5" /> : s.kind === 'keypress' ? <Hash className="size-3.5" /> : <Mic className="size-3.5" />}
            </span>
            <div className="min-w-0">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                {s.kind === 'play' ? 'Recording' : s.kind === 'keypress' ? 'Opt-out prompt · waits 5 seconds for a key' : s.kind === 'agent' ? 'AI conversation' : i === 0 && steps[1]?.kind === 'agent' ? 'Greeting' : i === 0 && steps.length > 1 ? 'Introduction' : 'Message'}
              </div>
              {s.kind === 'play' ? <audio controls src={s.url ?? undefined} className="mt-1 h-8 w-full max-w-xs" /> : <p className="mt-0.5">{s.text}</p>}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
