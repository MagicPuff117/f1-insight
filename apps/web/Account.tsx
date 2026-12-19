import {useContext,useEffect,useState,type ReactNode} from 'react'
import {api} from '../../packages/api/client'
import {t,toggleLanguage} from './locale'
import {ThemeContext} from './Theme'
import './account.css'

function AndroidDownload(){
  const {Capacitor}=window as Window & {Capacitor?:{isNativePlatform?:()=>boolean}}
  if(Capacitor?.isNativePlatform?.())return null
  const label=t('Скачать приложение для Android (APK)','Download the Android app (APK)')
  const origin=['localhost','127.0.0.1'].includes(location.hostname)?'https://f1insight.mooo.com':''
  return <a className="apkDownload" href={`${origin}/download/f1-insight.apk`}
    download="f1-insight.apk" aria-label={label} title={label}>
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>
    </svg>
    <b>{t('Скачать','Download')}</b> APK
  </a>
}

export function HomeLink({onHome}:{onHome:()=>void}){
  return <a className="homeLink" href="/" aria-label={t('F1 Insight — на главную','F1 Insight — home')}
    onClick={e=>{
      if(e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
      e.preventDefault()
      onHome()
    }}><strong><span>///</span> F1 INSIGHT</strong></a>
}

function ThemeToggle(){
  const {mode,setMode}=useContext(ThemeContext)
  if(!mode)return null
  return (
    <select className="themeSelect" aria-label={t('Тема','Theme')} value={mode} onChange={e=>setMode(e.target.value as 'system'|'light'|'dark')}>
      <option value="system">{t('Системная','System')}</option>
      <option value="light">{t('Светлая','Light')}</option>
      <option value="dark">{t('Тёмная','Dark')}</option>
    </select>
  )
}

export function Account({children}:{children:ReactNode}){
  const [user,setUser]=useState<string|null>()
  const [register,switchMode]=useState(false)
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const [login,setLogin]=useState('')
  useEffect(()=>{
    const expire=()=>{setUser(null);fail(t('Сессия истекла. Войдите снова.','Session expired. Sign in again.'))}
    const sync=(e:StorageEvent)=>{if(e.key==='f1-session-change')location.reload()}
    window.addEventListener('session-expired',expire)
    window.addEventListener('storage',sync)
    api.me().then(r=>setUser(r.login)).catch(()=>{setUser(null);fail(t('Сервер недоступен','Server unavailable'))})
    return ()=>{window.removeEventListener('session-expired',expire);window.removeEventListener('storage',sync)}
  },[])
  function change(name:string|null){
    setUser(name);fail('');switchMode(false)
    localStorage.setItem('f1-session-change',String(Date.now()))
  }
  async function submit(form:HTMLFormElement){
    if(busy)return
    const fields=new FormData(form)
    const password=String(fields.get('password'))
    const confirmation=register?String(fields.get('confirmation')):undefined
    if(new TextEncoder().encode(password).length>72||Array.from(password).length<10||!password.trim()){
      fail(t('Пароль: от 10 символов до 72 байт UTF-8.','Password: at least 10 characters, up to 72 UTF-8 bytes.'));return
    }
    if(register&&password!==confirmation){fail(t('Пароли не совпадают','Passwords do not match'));return}
    wait(true);fail('')
    try{
      await api.signIn({login,password,confirmation,remember:fields.has('remember')})
      const session=await api.me()
      if(!session.login)throw Error(t('Не удалось сохранить сессию. Проверьте cookies.','Session unavailable. Check your cookie settings.'))
      change(session.login)
    }catch(e){fail((e as Error).message)}finally{wait(false)}
  }
  async function logout(){
    wait(true)
    try{await api.logout();setLogin('');change(null)}
    catch(e){fail((e as Error).message)}finally{wait(false)}
  }
  if(user===undefined)return <main>{t('Проверяем вход…','Checking session…')}</main>
  if(user)return <>
    <div className="accountBar"><AndroidDownload/><small>{user}</small>
      <ThemeToggle />
      <button disabled={busy} onClick={logout}>{t('Выйти','Sign out')}</button>
      {error&&<small role="alert">{error}</small>}
    </div>
    {children}
  </>
  return <main className="account">
    <header><HomeLink onHome={()=>{fail('');switchMode(false);document.querySelector('.account')?.scrollTo(0,0)}}/><nav>
      <AndroidDownload/><button onClick={toggleLanguage}>{t('EN','RU')}</button>
    </nav></header>
    <section>
      <div className="kicker">{t('ЛИЧНЫЙ КАБИНЕТ','ACCOUNT')}</div>
      <h1>{register?t('Регистрация','Sign up'):t('Вход','Sign in')}<span>.</span></h1>
      <form onSubmit={e=>{e.preventDefault();void submit(e.currentTarget)}}>
        <label>{t('Логин','Username')}
          <input required name="login" autoComplete="username" value={login} onChange={e=>setLogin(e.target.value)}
            pattern={'[A-Za-z0-9_\\-]{3,32}'} maxLength={32} autoCapitalize="none" spellCheck={false}/>
        </label>
        {register&&<small>{t('3–32 символа: латинские буквы, цифры, дефис или _','3–32 characters: A–Z, digits, hyphen or _')}</small>}
        <label>{t('Пароль','Password')}
          <input key={String(register)} required name="password" type="password" autoComplete={register?'new-password':'current-password'}/>
        </label>
        {register&&<>
          <small>{t('Не менее 10 символов, до 72 байт.','At least 10 characters, up to 72 bytes.')}</small>
          <label>{t('Повторите пароль','Repeat password')}<input required type="password" autoComplete="new-password" name="confirmation"/></label>
        </>}
        <label className="remember"><input type="checkbox" name="remember" defaultChecked/>{t('Запомнить меня на 30 дней','Remember me for 30 days')}</label>
        <ThemeToggle />
        {error&&<p role="alert">{error}</p>}
        <button disabled={busy}>{busy?'…':register?t('Создать аккаунт','Create account'):t('Войти','Sign in')} →</button>
        <button type="button" disabled={busy} onClick={()=>{fail('');switchMode(!register)}}>
          {register?t('Уже есть аккаунт? Войти','Already registered? Sign in'):t('Зарегистрироваться','Create an account')}
        </button>
      </form>
    </section>
  </main>
}
