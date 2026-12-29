import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { getSession, login } from '../../entities/api'
import { ApiError, LOGIN_NEEDED, errorMessage } from '../../shared/api'
import { Modal, SubmitButton } from '../../shared/dialog'
import { Eye, EyeOff, LoaderCircle } from '../../shared/icons'
import { PRODUCT, useTitle } from '../../shared/page'
import { TipButton } from '../../shared/tip'
import { Banner } from '../../shared/ui'

/**
 * 要登录的先登录。用到一半登录过期时，登录框盖在原来的页面上面：页面不拆掉，没存的标注都还在，登录完接着存。
 */
export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'checking' | 'in' | 'out'>('checking')
  /** 进来过一次，下面的页面就一直留着。 */
  const [entered, setEntered] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const enter = useCallback(() => { setState('in'); setEntered(true); setError(null) }, [])

  const check = useCallback(async () => {
    try {
      const session = await getSession()
      if (session.logged_in) enter()
      else setState('out')
      setError(null)
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }, [enter])

  useEffect(() => { void check() }, [check])

  // 服务还没起来：隔一会儿再问
  useEffect(() => {
    if (state !== 'checking' || !error) return
    const timer = window.setInterval(() => void check(), 3000)
    return () => window.clearInterval(timer)
  }, [state, error, check])

  useEffect(() => {
    const ask = () => setState(current => current === 'in' ? 'out' : current)
    window.addEventListener(LOGIN_NEEDED, ask)
    return () => window.removeEventListener(LOGIN_NEEDED, ask)
  }, [])

  return <>
    {entered && children}
    {state === 'checking' && <main className="opening">
      {error ? <Banner kind="error">{error}。服务一启动，这里会自动接上。</Banner>
        : <p role="status"><LoaderCircle className="spin" />正在连接服务器…</p>}
    </main>}
    {/* 可能正开着别的对话框：用同一种办法打开，才盖得住它，也点得到 */}
    {state === 'out' && (entered
      ? <Modal className="login-card" aria-label="重新登录" closedby="none" onClose={() => {}}>
        <LoginForm intro="登录过期了，请重新登录。没存的标注都还在。" onDone={enter} /></Modal>
      : <LoginPage onDone={enter} />)}
  </>
}

function LoginPage({ onDone }: { onDone: () => void }) {
  useTitle('登录')
  return <main className="opening"><div className="login-card"><LoginForm intro="把图片标好，变成能训练的数据集。" onDone={onDone} /></div></main>
}

function LoginForm({ intro, onDone }: { intro: string; onDone: () => void }) {
  const [password, setPassword] = useState('')
  const [shown, setShown] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const errorId = useId()

  useEffect(() => input.current?.focus(), [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setShown(false) // 浏览器认得出是密码，才会问要不要记住
    setError(null)
    try {
      await login(password)
      onDone()
    } catch (failure) {
      setError(failure instanceof ApiError && failure.code === 'PASSWORD_WRONG' ? '密码不对，请再试一次' : errorMessage(failure))
      setBusy(false)
      input.current?.select()
    }
  }

  return <form onSubmit={submit}>
    <img src="/favicon.svg" alt="" width={40} height={40} />
    <h1>{PRODUCT}</h1>
    <p>{intro}</p>
    <div className="field">
      <label htmlFor="password">访问密码</label>
      <div className="password">
        <input ref={input} id="password" name="password" type={shown ? 'text' : 'password'} autoComplete="current-password" autoCapitalize="none" spellCheck={false}
          required readOnly={busy} value={password} aria-invalid={error !== null} aria-describedby={error ? errorId : undefined} onChange={event => setPassword(event.target.value)} />
        <TipButton className="icon-button" label="显示密码" tip={shown ? '藏起来' : '显示密码'} aria-pressed={shown} onClick={() => setShown(value => !value)}>
          {shown ? <EyeOff /> : <Eye />}</TipButton>
      </div>
      {error && <p id={errorId} className="is-error" role="alert">{error}</p>}
    </div>
    <SubmitButton busy={busy}>登录</SubmitButton>
  </form>
}
