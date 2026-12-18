import {useEffect,useRef,useState} from 'react'
import type {Race} from '../../packages/api/client'
import {Circuit} from './Circuit'
import {city,code,fmt,gp,locale,pad,t,track} from './locale'

type Props={races:Race[];year:number;index:number;select:(index:number)=>void;open:()=>void}
const monthOf=(r:Race)=>Number(r.date.slice(5,7))-1
const inEurope=(r:Race)=>r.lon>-9 && r.lon<25 && r.lat>36
const xy=(r:Race)=>[(r.lon+180)/360,(84-r.lat)/144]

export default function Atlas({races,year,index,select,open}:Props){
  const race=races[index]
  const [month,changeMonth]=useState(monthOf(race))
  const [zoom,setZoom]=useState(1)
  const [focus,center]=useState([.5,.5])
  const [hover,preview]=useState<Race>()
  const rounds=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const strip=rounds.current
    const item=strip?.children[index] as HTMLElement|undefined
    if(strip && item)strip.scrollLeft=item.offsetLeft-(strip.clientWidth-item.offsetWidth)/2
  },[index])
  function choose(i:number){
    const r=races[i]
    select(i);changeMonth(monthOf(r));preview(undefined)
    if(inEurope(r)){center([.522,.26]);setZoom(7)}
    else if(zoom>1){center(xy(r));setZoom(3)}
  }
  function resize(z:number){
    center(xy(race));setZoom(z)
  }
  const [offsetX,offsetY]=focus.map(v=>Math.max(1-zoom,Math.min(0,.5-v*zoom)))
  const monthStart=new Date(Date.UTC(year,month,1))
  const count=new Date(Date.UTC(year,month+1,0)).getUTCDate()
  const start=(monthStart.getUTCDay()+6)%7
  const events=races.filter(r=>monthOf(r)===month)
  const label=hover??race
  return <>
    <div className="atlas">
      <section className="world">
        <div className="mapTools">
          <strong><i/> {t('Карта этапов','Race map')}</strong>
          <div>
            <button onClick={()=>choose(inEurope(race)?index:races.findIndex(inEurope))}>{t('Европа','Europe')}</button>
            <button onClick={()=>resize(1)}>{t('Мир','World')}</button>
            <button aria-label={t('Уменьшить','Zoom out')} disabled={zoom===1} onClick={()=>resize(Math.max(1,zoom/2))}>−</button>
            <button aria-label={t('Увеличить','Zoom in')} disabled={zoom>=12} onClick={()=>resize(Math.min(12,zoom*2))}>+</button>
          </div>
        </div>
        <div className="viewport">
          <div className="land" style={{width:zoom*100+'%',height:zoom*100+'%',left:offsetX*100+'%',top:offsetY*100+'%'}}>
            {races.map((r,i)=>{
              const [x,y]=xy(r)
              const visible=x*zoom+offsetX>=0 && x*zoom+offsetX<=1 && y*zoom+offsetY>=0 && y*zoom+offsetY<=1
              return <button key={r.round} className={'pin'+(r.sprint?' sprint':'')} aria-pressed={i===index}
                aria-label={`${pad(r.round)} · ${gp(r)} · ${fmt(r.date)}`} tabIndex={visible?0:-1}
                onMouseEnter={()=>preview(r)} onMouseLeave={()=>preview(undefined)} onFocus={()=>preview(r)} onBlur={()=>preview(undefined)}
                style={{left:x*100+'%',top:y*100+'%'}} onClick={()=>choose(i)}>
                {(hover?hover===r:i===index) && <b className={y*zoom+offsetY<.17?'below':''}>{pad(r.round)} / {code(r)}</b>}
              </button>
            })}
          </div>
        </div>
        <div className="mapFoot"><small>{pad(label.round)} · {gp(label)} · {fmt(label.date)}</small>
          <small><i/> {t('Гонка','Race')} <i/> {t('Спринт','Sprint')}</small></div>
      </section>
      <section className="month">
        <div className="legend">
          <button aria-label={t('Предыдущий месяц','Previous month')} disabled={month===0} onClick={()=>changeMonth(month-1)}>‹</button>
          <h2>{monthStart.toLocaleString(locale,{month:'long',timeZone:'UTC'})} {year}</h2>
          <button aria-label={t('Следующий месяц','Next month')} disabled={month===11} onClick={()=>changeMonth(month+1)}>›</button>
        </div>
        <div className="days" key={month}>
          {t('ПН ВТ СР ЧТ ПТ СБ ВС','MO TU WE TH FR SA SU').split(' ').map(d=><small key={d}>{d}</small>)}
          {Array.from({length:count},(_,i)=>{
            const r=events.find(e=>Number(e.date.slice(8))===i+1)
            return <div key={i} style={i===0?{gridColumn:start+1}:undefined}>{r?
              <button onClick={()=>choose(races.indexOf(r))} title={gp(r)} aria-pressed={race===r}>{i+1}</button>:i+1}</div>
          })}
        </div>
        {events.length?events.map(r=><button key={r.round} className="dateRow" aria-pressed={race===r} onClick={()=>choose(races.indexOf(r))}>
          <strong>{r.date.slice(8)}</strong>{city(r)}<small>{r.sprint?'◆ ':''}{code(r)}</small>
        </button>):<small>{t('В этом месяце гонок нет','No races this month')}</small>}
      </section>
    </div>
    <section className="spotlight" key={race.round}>
      <Circuit race={race}/>
      <div aria-live="polite">
        <div className="kicker">{t('ЭТАП','ROUND')} {pad(race.round)} / {races.length} {race.sprint && t(' · СПРИНТ',' · SPRINT')}</div>
        <h2>{gp(race)}</h2>
        <small>{fmt(race.start)} – {fmt(race.date)} · {track(race)}</small>
      </div>
      <button className="primary" onClick={open}>{t('Открыть уикенд','Open weekend')} →</button>
    </section>
    <div className="rounds" ref={rounds}>{races.map((r,i)=><button key={i} title={gp(r)} aria-pressed={index===i} onClick={()=>choose(i)}>
      <small>{pad(r.round)}</small>{code(r)}
    </button>)}</div>
  </>
}
