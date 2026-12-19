import {useEffect, useRef, useState} from 'react'
import {api, type Race, type Session} from '../../packages/api/client'

import {locale,person,t,ru} from './locale'
const labels = {FP1:'FP1', FP2:'FP2', FP3:'FP3', SQ:t('Спринт-квал.','Sprint qualifying'), S:t('Спринт','Sprint'), Q:t('Квалификация','Qualifying'), R:t('Гонка','Race')}
const names = {...labels, FP1:t('Тренировка 1','Practice 1'), FP2:t('Тренировка 2','Practice 2'), FP3:t('Тренировка 3','Practice 3'), SQ:t('Квалификация к спринту','Sprint qualifying')}
const status:Record<string,string>={'Retired':'Сход','Did not start':'Не стартовал','Finished':'Финиш','Disqualified':'Дисквалификация','Lapped':'Отставание на круг и более'}

function SessionResults({session:s,compare,race,focusPosition}: {session:Session;compare:(id:string)=>void;race:Race;focusPosition?:number}) {
  const [pilot, setPilot] = useState('')
  const focusRow=useRef<HTMLDivElement>(null)
  useEffect(()=>{focusRow.current?.scrollIntoView({block:'center'})},[focusPosition,s.code])
  const weather = s.weather
  const qualifying = s.code==='Q' || s.code==='SQ'
  const practice = s.code.startsWith('FP')
  const fastest = s.rows.find(r=>r.fastest)
  const best = s.rows.flatMap(row=>(row.times ?? []).flatMap((time,i)=>time ? [{row,time,i}] : []))
    .sort((a,b)=>a.time.localeCompare(b.time))[0]
  const filtered = s.rows.filter(row=>`${person(row.driver)} ${row.driver} ${row.team}`.toLowerCase().includes(pilot.trim().toLowerCase()))
  return <>
    <h3>{names[s.code]}</h3>
    <small>{new Date(s.start).toLocaleString(locale,{dateStyle:'medium',timeStyle:'short',timeZone:'UTC'})} UTC</small>
    {weather ? <div className="weather">
      <div><small>{t('Воздух','Air')}</small>{weather.air ?? '—'} °C</div>
      <div><small>{t('Трасса','Track')}</small>{weather.track ?? '—'} °C</div>
      <div><small>{t('Ветер','Wind')}</small>{weather.wind ?? '—'} {t('м/с','m/s')}</div>
      <div><small>{t('Влажность','Humidity')}</small>{weather.humidity ?? '—'}%</div>
      <small>{t('Средние за сессию','Session averages')} · {weather.samples} {t('замеров','samples')} · {weather.rain===null?t('Осадки неизвестны','Rain unknown'):weather.rain?t('Был дождь','Rain'):t('Без дождя','No rain')}</small>
    </div> : <p>{t('Погодных замеров нет.','Weather unavailable.')}</p>}
    {fastest ? <p className="fast">{t('Быстрейший круг','Fastest lap')} · {person(fastest.driver)} · {fastest.best} · {t('круг','lap')} {fastest.lap}</p>
      : best ? <p className="fast">{t('Лучшее время','Best time')} · {person(best.row.driver)} · {best.time} {qualifying && `· ${s.code}${best.i+1}`}</p>
      : <small>{t('Лучшее время недоступно','Best time unavailable')}</small>}
    {!s.rows.length ? <p>{t('Протокол пока недоступен.','Results unavailable.')}</p> : <>
      <input type="search" value={pilot} onChange={e=>setPilot(e.target.value)} placeholder={t('Пилот или команда','Driver or team')} aria-label={t('Поиск в протоколе','Search results')}/>
      {filtered.map((r,i)=><div className={`protocol${String(r.position)===String(focusPosition??'')?' focused':''}`} key={i}
        ref={String(r.position)===String(focusPosition??'')?focusRow:undefined}>
        <div><small>{r.position ?? '—'}</small><b>{person(r.driver)}</b><small>{r.team}</small>
          {s.code==='R' && r.driverId && race.participants.includes(r.driverId) && <button onClick={()=>{compare(r.driverId!);window.scrollTo(0,0)}}>{t('Сравнить','Compare')} →</button>}</div>
        {qualifying ? <div className="splits">{[0,1,2].map(n=><div key={n}><small>{s.code}{n+1}</small>{r.times?.[n] ?? '—'}</div>)}</div>
         : practice ? <p>{r.times?.[0] ?? r.status ?? '—'} · {t('кругов','laps')}: {r.laps ?? '—'}</p>
         : <>
           <p>{r.time || (ru && status[r.status??'']) || r.status} · {r.points} {t('очк.','pts')}</p>
           <small>{t('Старт','Grid')}: {r.grid==='0'?t('пит-лейн / н/д','pit lane / n/a'):r.grid} · {t('Кругов','Laps')}: {r.laps}</small>
           <small className={r.fastest?'fast':''}>{t('Лучший круг','Best lap')}: {r.best ?? '—'} {r.lap && `· №${r.lap}`}</small>
         </>}
      </div>)}
      {!filtered.length && <p>{t('Нет совпадений','No matches')}</p>}
    </>}
    <small>Jolpica F1 · <a href="https://openf1.org/" target="_blank" rel="noreferrer">OpenF1 ↗</a></small>
  </>
}

export default function Weekend({race,year,results,compare,focus}: {race:Race;year:number;results:boolean;compare:(id:string)=>void;
  focus?:{id:number;session?:Session['code'];position?:number}}) {
  const [sessions, set] = useState<Session[]>([])
  const [code, pick] = useState(results?'R':'FP1')
  const [failure, fail] = useState(false)
  const [retry, again] = useState(0)
  useEffect(()=>{if(focus?.session)pick(focus.session)},[focus?.id])
  useEffect(()=>{
    let active = true
    fail(false)
    api.weekend(year,race.round).then(data=>{if(active)set(data.sessions)}).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[year,race.round,retry])
  const current = sessions.find(s=>s.code===code) ?? sessions[0]
  return <section className="sheet">
    <nav className="sessions">{sessions.filter(s=>results?['Q','SQ','S','R'].includes(s.code):true).map(s=>
      <button key={s.code} aria-pressed={current===s} onClick={()=>pick(s.code)}>{labels[s.code]} · {s.start.slice(5,10).split('-').reverse().join('.')}</button>)}</nav>
    {failure ? <button onClick={()=>again(retry+1)}>{t('Загрузить ещё раз','Retry')}</button> :
      current ? <SessionResults key={current.code} session={current} compare={compare} race={race} focusPosition={current.code===focus?.session?focus.position:undefined}/> : t('Загружаем протокол…','Loading results…')}
  </section>
}
