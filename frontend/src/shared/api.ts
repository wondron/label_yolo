/** 请求没成功。message 可以直接给人看，code 用来分情况处理。 */
export class ApiError extends Error {
  readonly status: number | null
  readonly code: string | null

  constructor(message: string, status: number | null = null, code: string | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

const UNREACHABLE = '连不上服务器，请确认服务在运行'

/** 登录过期、服务器换了密码：不管哪个请求碰上的，都会发出这个事件，页面据此请人重新登录。 */
export const LOGIN_NEEDED = 'label-yolo:login'

function failure(payload: unknown, status: number, action: string): ApiError {
  const body = (typeof payload === 'object' && payload !== null ? payload : {}) as Record<string, unknown>
  // 后端没开时，开发服务器的转发会回一个没有内容的 500
  if (typeof body.detail !== 'string') return new ApiError(status >= 500 ? UNREACHABLE : `${action}没成功（HTTP ${status}）`, status)
  const code = typeof body.error === 'string' ? body.error : null
  if (code === 'LOGIN_REQUIRED') window.dispatchEvent(new Event(LOGIN_NEEDED))
  const trace = code === 'INTERNAL_ERROR' ? `（追踪号 ${body.trace_id}）` : ''
  return new ApiError(`${action}没成功：${body.detail}${trace}`, status, code)
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  json?: unknown
  signal?: AbortSignal
  /** 在做什么，出错时写在前面：「{action}没成功：……」 */
  action: string
}

export async function request<T>(path: string, { method = 'GET', json, signal, action }: RequestOptions): Promise<T> {
  let response: Response
  let payload: unknown = null
  try {
    response = await fetch(path, {
      method, signal,
      ...(json === undefined ? {} : { body: JSON.stringify(json), headers: { 'Content-Type': 'application/json' } }),
    })
    if (response.status !== 204) payload = await response.json().catch(() => null)
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(UNREACHABLE)
  }
  if (signal?.aborted) throw new DOMException('不要了', 'AbortError')
  if (!response.ok) throw failure(payload, response.status, action)
  return payload as T
}

export interface UploadOptions {
  query: Record<string, string>
  signal: AbortSignal
  action: string
  /** 已经发出去的比例，0 到 1。 */
  onProgress?: (fraction: number) => void
}

/** 把文件原样发出去。用 XMLHttpRequest：fetch 看不到上传的进度。 */
export function upload<T>(path: string, file: File, { query, signal, action, onProgress }: UploadOptions): Promise<T> {
  return new Promise((resolve, reject) => {
    const aborted = () => new DOMException('上传已停止', 'AbortError')
    if (signal.aborted) { reject(aborted()); return }
    const xhr = new XMLHttpRequest()
    const stop = () => xhr.abort()
    xhr.open('POST', `${path}?${new URLSearchParams(query)}`)
    xhr.setRequestHeader('Content-Type', 'application/octet-stream')
    xhr.upload.onprogress = event => { if (event.lengthComputable) onProgress?.(event.loaded / event.total) }
    xhr.onload = () => {
      let payload: unknown = null
      try { payload = JSON.parse(xhr.responseText) } catch { /* 不是 JSON，下面处理 */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(payload as T)
      else reject(failure(payload, xhr.status, action))
    }
    xhr.onerror = () => reject(new ApiError(UNREACHABLE))
    xhr.onabort = () => reject(aborted())
    xhr.onloadend = () => signal.removeEventListener('abort', stop)
    signal.addEventListener('abort', stop, { once: true })
    xhr.send(file)
  })
}

export function errorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : '操作没成功，请重试'
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}
