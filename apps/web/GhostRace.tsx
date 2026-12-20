import {useEffect,useMemo,useRef,useState} from 'react'
import {api,type Race,type Driver,type Lap,type Trace} from '../../packages/api/client'
import {t,track,ru} from './locale'
import {StartFinish} from './StartFinish'
import './ghost.css'

type Props={race:Race;year:number;drivers:Driver[];colors:string[];laps:Lap[];traces:Trace[];length:number}
type Point=[number,number]
const seconds=(v:number)=>`${v.toFixed(3).replace('.',ru?',':'.')} ${t('с','s')}`
const clock=(s:number)=>`${Math.floor(s/60)}:${(s%60).toFixed(3).padStart(6,'0')}`
const mix=(a:number,b:number,u:number)=>a+(b-a)*u

function timeline(trace:Trace,duration:number,length:number){
  const rows=trace.samples.map(s=>({m:s[0],v:s[1],brake:s[3],gear:s[4],time:s[6]!}))
  if(rows.length<2||rows.some((r,i)=>!Number.isFinite(r.time)||r.time<0||r.time>duration||
    r.m<0||r.m>length||i>0&&(rows[i-1].time>r.time||rows[i-1].m>r.m)))return null
  rows.unshift({...rows[0],m:0,time:0})
  rows.push({...rows.at(-1)!,m:length,time:duration})
  return (key:'m'|'time',value:number)=>{
    if(value<=0)return rows[0]
    if(value>=rows.at(-1)![key])return rows.at(-1)!
    let l=0,h=rows.length-1
    while(h-l>1){
      const mid=(h+l)>>1
      if(rows[mid][key]<value)l=mid
      else h=mid
    }
    const a=rows[l],b=rows[h],u=(value-a[key])/(b[key]-a[key])
    return {...(u<.5?a:b),m:mix(a.m,b.m,u),v:mix(a.v,b.v,u),time:mix(a.time,b.time,u)}
  }
}

export default function GhostRace({race,year,drivers,colors,laps,traces,length}:Props){
  const [points,shape]=useState<Point[]>()
  const [time,seek]=useState(0),[speed,rate]=useState(2),[playing,play]=useState(false)
  const [comment,show]=useState(''),[busy,wait]=useState(false)
  const root=useRef<HTMLElement>(null)
  const analysis=useRef<HTMLParagraphElement>(null)
  useEffect(()=>{if(comment)analysis.current?.scrollIntoView({block:'nearest'})},[comment])
  const dialog=useRef<HTMLDialogElement>(null)
  const [expanded,expand]=useState(false)
  useEffect(()=>{if(expanded)dialog.current?.showModal()},[expanded])
  const end=Math.max(...laps.map(l=>l.seconds))
  const lines=useMemo(()=>traces.map((tr,i)=>timeline(tr,laps[i].seconds,length)),[traces,laps,length])
  const path=useMemo(()=>points?.join(' '),[points])
  useEffect(()=>{
    let active=true
    root.current?.scrollIntoView({block:'start'})
    fetch(`/${race.circuit}.json`).then(r=>r.json()).then(data=>{if(active)shape(data.points??[])})
      .catch(()=>{if(active)shape([])})
    return ()=>{active=false}
  },[race.circuit])
  useEffect(()=>{
    if(!playing)return
    let previous=performance.now(),frame=0
    function tick(now:number){
      const elapsed=Math.max(0,now-previous)*speed/1000
      previous=now
      seek(old=>Math.min(end,old+elapsed))
      frame=requestAnimationFrame(tick)
    }
    frame=requestAnimationFrame(tick)
    const pause=()=>{if(document.hidden)play(false)}
    document.addEventListener('visibilitychange',pause)
    return ()=>{cancelAnimationFrame(frame);document.removeEventListener('visibilitychange',pause)}
  },[playing,speed,end])
  useEffect(()=>{if(time>=end)play(false)},[time,end])
  if(!points)return <section ref={root}>Ghost Race …</section>
  if(points.length<2||lines.some(l=>!l))return <section>{t('Для повтора нужны схема и временные метки OpenF1.','Replay requires a track map and OpenF1 timestamps.')}</section>
  const cars=lines.map(line=>line!('time',time))
  const common=Math.min(...cars.map(r=>r.m))
  const delta=lines[0]!('m',common).time-lines[1]!('m',common).time
  const leader=delta>0?1:0
  const winner=laps[0].seconds>laps[1].seconds?1:0
  const gains=laps[winner].sectors.map((a,i)=>{
    const b=laps[1-winner].sectors[i]
    return a&&b?Math.round((b-a)*1000)/1000:NaN
  })
  const key=gains.indexOf(Math.max(...gains))
  const valid=key>=0&&gains[key]>0&&laps[0].seconds!==laps[1].seconds
  function position(m:number){
    const n=Math.max(0,Math.min(1,m/length))*(points!.length-1)
    const i=Math.min(Math.floor(n),points!.length-2)
    return points![i].map((x,j)=>mix(x,points![i+1][j],n-i))
  }
  function jump(i:number){
    play(false)
    seek(laps[winner].sectors.slice(0,i).reduce<number>((sum,n)=>sum+(n??0),0))
  }
  async function explain(){
    wait(true);show('')
    const gap=Math.abs(laps[0].seconds-laps[1].seconds)
    const timing=`${drivers[winner].code} · ${t('выигрыш за круг','lap advantage')}: ${seconds(gap)}. S${key+1}: ${seconds(gains[key])}.`
    const fallback=t('По протоколу','Recorded timing')
    try{
      const result=await api.ghost({season:year,round:race.round,left:drivers[0].id,right:drivers[1].id,
        leftLap:laps[0].n,rightLap:laps[1].n,sensors:false,focus:'telemetry'})
      if(result.sector.sector!==key+1||Math.abs(result.sector.gap-gap)>.0005||result.sector.gains.some((v,i)=>v!==gains[i])){
        show(t('Данные изменились. Загрузите круги заново.','Timing changed. Reload the laps.'))
      }else if(result.source==='timing'||!result.commentary){
        show(`${fallback} · ${result.summary||timing}\n`+t('Комментарий AI не удалось подтвердить. Можно запросить его ещё раз.','The AI comment could not be verified. You can try again.'))
      }else show(`${result.summary||timing}\n${result.model} · ${result.commentary}`)
    }catch(e){
      show(`${fallback} · ${timing}\n${t('AI-разбор недоступен','AI analysis unavailable')}: ${(e as Error).message}`)
    }finally{wait(false)}
  }
  const body=<>
    <div className="ghHead"><h2>GHOST <em>RACE</em></h2><small>{track(race)} · {year}</small>
      <button onClick={()=>expand(!expanded)} aria-label={expanded?t('Свернуть','Collapse'):t('Развернуть','Expand')}>{expanded?'✕':'⛶'}</button>
    </div>
    <div className="ghBoard">
      {drivers.map((d,i)=><div key={d.id} style={{borderLeft:`5px solid ${colors[i]}`}}>
        <strong>{d.code} · {t('круг','lap')} {laps[i].n}</strong>
        <div>{time>=laps[i].seconds?clock(laps[i].seconds):`${Math.round(cars[i].v)} ${t('км/ч','km/h')}`}</div>
        <small>{time>=laps[i].seconds?t('Финиш','Finish'):`${t('Передача','Gear')} ${cars[i].gear??'—'} ${cars[i].brake?t('· тормоз','· brake'):''}`}</small>
      </div>)}
    </div>
    <div className="ghMap">
      <div className="ghGap">{time===end?t('Финиш','Finish'):clock(time)} · {Math.abs(delta)<.0005?t('Вровень','Level'):`${drivers[leader].code} ${time===end?'':'≈ ' }−${seconds(Math.abs(delta))}`}</div>
      <svg viewBox="-35 -48 670 426" role="img" aria-label={t('Дуэль на схеме трассы','Duel on track map')}>
        <polyline fill="none" stroke="#384358" strokeWidth="14" strokeLinejoin="round" points={path}/>
        <polyline fill="none" stroke="#99a9c2" strokeWidth="1.5" strokeDasharray="5 6" points={path}/>
        {cars.map((car,i)=>{
          const progress=car.m/length
          const trail=Math.min(.055,progress)
          return <polyline key={i} points={path} pathLength={1} stroke={colors[i]} opacity=".9"
            fill="none" strokeWidth={i?5:12} strokeLinecap="round" strokeLinejoin="round"
            strokeDasharray={`${trail} 2`} strokeDashoffset={trail-progress}/>
        })}
        <StartFinish points={points}/>
        {cars.map((car,i)=>{
          const [x,y]=position(car.m)
          const dy=i?34:-34
          const lx=Math.max(0,Math.min(600,x+(i?32:-32)))
          return <g key={i}>
            <path d={`M${x} ${y}L${lx} ${y+dy}`} stroke={colors[i]} strokeWidth="2"/>
            <circle cx={x} cy={y} r={i?7:12} fill={colors[i]} stroke="#fff" strokeWidth="2"/>
            <rect x={lx-30} y={y+dy-14} width="60" height="28" rx="6" fill="#0b1019" stroke={colors[i]} strokeWidth="2"/>
            <text x={lx} y={y+dy+7} textAnchor="middle">{drivers[i].code}</text>
          </g>
        })}
      </svg>
    </div>
    <input type="range" min="0" max={end} step=".001" value={time} aria-label={t('Время повтора','Replay time')}
      onChange={e=>{play(false);seek(+e.target.value)}}/>
    <div className="ghControls">
      <button onClick={()=>{if(time>=end)seek(0);play(!playing)}}>{playing?t('Ⅱ Пауза','Ⅱ Pause'):time>=end?t('↻ Повтор','↻ Replay'):t('▶ Старт','▶ Play')}</button>
      {[1,2,4,8].map(n=><button key={n} aria-pressed={speed===n} onClick={()=>rate(n)}>{n}×</button>)}
    </div>
    {valid&&<>
      <div className="ghSectors">{gains.map((gain,i)=><button key={i} onClick={()=>jump(i)} style={{borderColor:colors[gain>=0?winner:1-winner]}}>
        S{i+1} {i===key?'★':''}<br/>{gain===0?'=':`${drivers[gain>0?winner:1-winner].code} −${Math.abs(gain).toFixed(3).replace('.',ru?',':'.')}`}</button>)}</div>
      <p>{t('Главный выигрыш','Biggest gain')}: {drivers[winner].code} · S{key+1} · {seconds(gains[key])} <button onClick={()=>{jump(key);play(true)}}>{t('▶ Показать','▶ Watch')}</button></p>
      <button disabled={busy} onClick={explain}>{busy?t('Анализируем…','Analysing…'):t('✦ AI-разбор дуэли','✦ AI race analysis')}</button>
      {comment&&<p ref={analysis} className="ghComment" aria-live="polite">{comment}</p>}
    </>}
    <small className="ghNote">OpenF1 · {t('Виртуальный общий старт. Положение и отрыв по дистанции приблизительные. Секторы и финиш — по протоколу.','Virtual shared start. Positions and live gap are estimates. Sector and finish times use recorded timing.')}</small>
  </>
  return <section className="ghost" ref={root} aria-label="Ghost Race">
    {expanded?<dialog className="ghDialog" ref={dialog} onClose={()=>expand(false)} aria-label="Ghost Race">{body}</dialog>:body}
  </section>
}
