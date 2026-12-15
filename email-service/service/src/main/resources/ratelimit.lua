-- Two token buckets checked together: the whole SES account (KEYS[1]) and one tenant (KEYS[2]).
-- ARGV[1] account rate/s, ARGV[2] tenant rate/s. Burst = one second of rate.
-- Takes a token from both or from neither. Returns 0 when granted, otherwise milliseconds to wait.
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

local function state(key, rate)
  local v = redis.call('HMGET', key, 'tokens', 'ts')
  local tokens = tonumber(v[1])
  local ts = tonumber(v[2])
  if tokens == nil or ts == nil then
    return rate, now
  end
  return math.min(rate, tokens + math.max(0, now - ts) * rate / 1000), now
end

local ar = tonumber(ARGV[1])
local tr = tonumber(ARGV[2])
local a = state(KEYS[1], ar)
local b = state(KEYS[2], tr)

local wait = 0
if a < 1 then wait = math.max(wait, math.ceil((1 - a) * 1000 / ar)) end
if b < 1 then wait = math.max(wait, math.ceil((1 - b) * 1000 / tr)) end
if wait == 0 then
  a = a - 1
  b = b - 1
end
redis.call('HSET', KEYS[1], 'tokens', a, 'ts', now)
redis.call('HSET', KEYS[2], 'tokens', b, 'ts', now)
redis.call('PEXPIRE', KEYS[1], 60000)
redis.call('PEXPIRE', KEYS[2], 60000)
return wait
