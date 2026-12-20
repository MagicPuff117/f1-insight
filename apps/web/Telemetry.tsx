import {useEffect,useState,useRef} from 'react'
import GhostRace from './GhostRace'
import {InsightPanel} from './InsightPanel'
import {api,type Driver,type Race,type Trace,type Pace,type Lap} from '../../packages/api/client'
import {Circuit} from './Circuit'
import {compound,person,t} from './locale'

type Pair = {drivers:Driver[];colors:string[]}
type Options = Pair & {race:Race;year:number;eligible:Driver[];strategy:boolean;choose:(i:number,id:string)=>void;onLaps:(laps:number[])=>void;
  restore?:{id:number;laps:number[];ghost?:boolean}}
const kmh=t('км/ч','km/h')
const sec=t('с','s')
const tyres:Record<string,string>={SOFT:'var(--tyre-soft)',MEDIUM:'var(--tyre-medium)',HARD:'var(--tyre-hard)',INTERMEDIATE:'var(--tyre-intermediate)',WET:'var(--tyre-wet)'}
const time=(s:number)=>`${Math.floor(s/60)}:${(s%60).toFixed(3).padStart(6,'0')}`

function Plot({series,colors,marker,label}:{
  series:number[][][];colors:string[];marker?:number;label:string
}){
  const values=series.flat().map(p=>p[1])
  if(!values.length)return <p>{t('Нет замеров','No samples')}</p>
  const low=Math.floor(Math.min(...values)),high=Math.ceil(Math.max(...values))+1
  const x=(n:number)=>50+735*n
  const y=(v:number)=>185-165*(v-low)/(high-low)
  return <svg viewBox="0 0 800 205" role="img" aria-label={label}>
    {[low,(low+high)/2,high].map(v=><g key={v}>
      <text x="0" y={y(v)+5} fill="#acafbf" fontSize="16">{v.toFixed(0)}</text>
      <path d={`M50 ${y(v)}H785`} stroke="#434450" strokeDasharray="5 5"/>
    </g>)}
    {series.map((line,i)=><g key={i} stroke={colors[i]}>
      <polyline strokeWidth="3" strokeLinejoin="round" fill="none" points={line.map(([a,b])=>`${x(a)},${y(b)}`).join(' ')}/>
      {line.length<100 && line.map(([a,b])=><circle key={a} cx={x(a)} cy={y(b)} r={3} fill={colors[i]}/>)}
    </g>)}
    {marker!==undefined && <path d={`M${x(marker)} 5V195`} stroke="white" strokeWidth={2}/>}
  </svg>
}

function Sensors({drivers,colors,traces,length,race}:Pair & {traces:Trace[];length:number;race:Race}){
  const [m,move]=useState(0)
  const [channel,pick]=useState(1)
  const names=['',t('Скорость, км/ч','Speed, km/h'),t('Газ, %','Throttle, %'),t('Тормоз, вкл./выкл.','Brake, on/off'),t('Передача','Gear'),t('Обороты, об/мин','Engine, rpm')]
  const corners=traces[0].corners
  const nearest=traces.map(t=>t.samples.reduce((a,b)=>Math.abs(a[0]-m)<Math.abs(b[0]-m)?a:b))
  const delta=nearest[0][1]-nearest[1][1]
  return <section>
    <h2>{t('Преимущество по скорости','Speed advantage')}</h2>
    <div className="legend">{drivers.map((d,i)=><b key={i} style={{color:colors[i]}}>{d.code}</b>)}</div>
    <Circuit race={race} traces={traces} colors={colors} m={m} move={move}/>
    <small>{t('Нажмите на трассу. Серый — разница менее 2 км/ч. Цвет показывает скорость, а не выигрыш времени.','Tap the track. Grey means less than 2 km/h difference. Colour shows local speed, not time gained.')}</small>
    <p>≈ {m} {t('м','m')} · {delta?`${drivers[delta>0?0:1].code} ${t('быстрее на','faster by')} ${Math.abs(delta)} ${kmh}`:t('Скорости равны','Equal speeds')}</p>
    <select value={channel} aria-label={t('Канал датчика','Sensor channel')} onChange={e=>pick(+e.target.value)}>
      {names.map((name,i)=>i>0 && <option value={i} key={i}>{name}</option>)}
    </select>
    <div className="legend">{nearest.map((p,i)=><b key={i} style={{color:colors[i]}}>{drivers[i].code} · {p[channel]===null?'—':channel===3?p[3]?t('да','yes'):t('нет','no'):p[channel]}</b>)}</div>
    <Plot label={names[channel]} colors={colors} marker={m/length}
      series={traces.map(t=>t.samples.flatMap(p=>p[channel]===null?[]:[[p[0]/length,channel===3?Number(!!p[3]):Number(p[channel])]]))}/>
    <input type="range" min={0} max={length} value={m} aria-label={t('Метры от начала круга','Distance in metres')} onChange={e=>move(+e.target.value)}/>
    <div className="turns">{corners.map((c,i)=>{
      const next=corners[i+1]
      return <div key={i}>
        <button onClick={()=>move(Math.round(c.fraction*length))}>T{c.name}</button>
        {next && (next.fraction-c.fraction)*length>480 &&
          <button onClick={()=>move(Math.round((c.fraction+next.fraction)*length/2))}>T{c.name}–T{next.name}</button>}
      </div>
    })}</div>
    <small>{t('Дистанция оценена по скорости. Сравниваются ближайшие замеры. Заряд и мощность ERS недоступны.','Distance estimated from speed. Nearest samples compared. ERS charge and power unavailable.')} {corners.length?t('T — ориентир MultiViewer, T–T — середина длинного участка.','T: approximate turn via MultiViewer. T–T: midpoint of a long section.'):t('Нет разметки поворотов.','Turn markers unavailable.')}</small>
  </section>
}

function Details({drivers,colors,year,race,strategy,onLaps,restore}:Options){
  const round=race.round
  const [pace,set]=useState<Pace[]>([])
  const [laps,select]=useState<Lap[]>([])
  useEffect(()=>{onLaps(laps.map(l=>l.n));return ()=>onLaps([])},[laps,onLaps])
  const [traces,draw]=useState<Trace[]>([])
  const loading=useRef(false)
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  async function load(requested?:number[]){
    if(loading.current)return
    loading.current=true
    wait(true);fail('')
    try{
      if(!pace.length){
        const rows:Pace[]=[]
        for(const d of drivers)rows.push(await api.pace(year,round,d.id))
        set(rows)
        const restored=requested?.length===2?rows.map((p,i)=>p.laps.find(l=>l.n===requested[i])):[]
        const shared=rows[0].laps.flatMap(a=>{
          const b=rows[1].laps.find(l=>l.n===a.n)
          return b?[[a,b]]:[]
        })
        const clean=shared.filter(pair=>pair[0].n>1 && pair.every((l,i)=>!l.out&&!rows[i].pits.some(p=>p.n===l.n)))
        const best=(clean.length?clean:shared).sort(([a,b],[c,d])=>a.seconds+b.seconds-c.seconds-d.seconds)[0]
        const fallback=best??rows.map(p=>p.laps.reduce((a,b)=>a.seconds<b.seconds?a:b))
        const selected=restored.length===2&&restored.every(Boolean)?restored as Lap[]:fallback
        if(restored.length===2&&!restored.every(Boolean))fail(t('Сохранённые круги недоступны. Показан ближайший доступный выбор.','Saved laps are unavailable. The closest available selection is shown.'))
        select(selected)
        if(restore?.ghost&&restored.length===2&&restored.every(Boolean)){
          const pair:Trace[]=[]
          for(const [i,d] of drivers.entries())pair.push(await api.trace(year,round,d.id,selected[i].n))
          draw(pair)
        }
      }else{
        const data:Trace[]=[]
        for(const [i,d] of drivers.entries())data.push(await api.trace(year,round,d.id,laps[i].n))
        draw(data)
      }
    }catch(e){fail((e as Error).message)}finally{wait(false);loading.current=false}
  }
  useEffect(()=>{
    if(!restore)return
    if(!pace.length){if(!busy)void load(restore.laps);return}
    const restored=pace.map((p,i)=>p.laps.find(l=>l.n===restore.laps[i]))
    if(restored.every(Boolean)){select(restored as Lap[]);draw([]);fail('')}
    else fail(t('Сохранённые круги недоступны для этой пары.','Saved laps are unavailable for this pair.'))
  },[restore?.id])
  const last=Math.max(1,...pace.flatMap(p=>p.laps.map(l=>l.n)))
  function change(rows:Lap[]){select(rows);draw([]);fail('')}
  const common=pace[0]?.laps.filter(l=>pace[1].laps.some(r=>r.n===l.n)) ?? []
  return <>
    {!!pace.length && <>
      <section hidden={!strategy}>
        <h2>{t('Гонка · время круга, с','Race · lap times, s')}</h2>
        <div className="legend">{drivers.map((d,i)=><b key={i} style={{color:colors[i]}}>{d.code}</b>)}</div>
        <Plot label={t('Темп по кругам','Lap pace')} colors={colors} series={pace.map(p=>p.laps.map(l=>[(l.n-1)/Math.max(1,last-1),l.seconds]))}/>
        <div className="legend"><small>{t('Круг','Lap')} 1</small><small>{last}</small></div>
        <small>{t('Включены пит-стопы и нейтрализации. Линия соединяет доступные замеры.','Includes pit stops and neutralisations. Lines connect available samples.')}</small>
        {pace.map((p,i)=><div key={i}>
          <h3 style={{color:colors[i]}}>{person(drivers[i].name)}</h3>
          <div className="rubber">{p.stints.map((s,n)=><div key={n} style={{left:`${100*(s.first-1)/last}%`,width:`${100*(s.last-s.first+1)/last}%`,background:tyres[s.tyre??'']??'#777'}}/>)}</div>
          {!p.stints.length && <small>{t('Нет данных о шинах','Tyres unavailable')}</small>}
          {p.stints.map((s,n)=><p key={n}><b style={{color:tyres[s.tyre??'']}}>{compound(s.tyre)}</b> · {t('круги','laps')} {s.first}–{s.last} · {s.age===0?t('новые','new'):`${t('пробег на старте','initial age')}: ${s.age??'—'} ${t('кр.','laps')}`}</p>)}
          {p.pits.map((pit,n)=><p key={n}><small>{t('Круг','Lap')} {pit.n} · {t('пит-лейн','pit lane')} {pit.lane??'—'} {sec} · {t('остановка','stop')} {pit.stop??'—'} {sec}</small></p>)}
        </div>)}
      </section>
      <section>
        <h2>{t('Сопоставить круги','Compare laps')}</h2>
        <small>{common.length?t('По умолчанию — общий круг с лучшей суммой времён, по возможности без старта и пит-стопов.','Defaults to the fastest combined lap, avoiding starts and pit laps where possible.'):t('Общих кругов нет. Выбраны лучшие времена каждого пилота.','No shared laps. Each driver’s fastest lap is selected.')}</small>
        {laps[0].n!==laps[1].n&&<p>{t('Выбраны разные круги. Пробег шин, запас топлива и трафик могут отличаться.','Different laps selected. Tyre age, fuel load and traffic can differ.')}</p>}
        <select disabled={busy} aria-label={t('Общий круг','Same lap')} value={laps[0].n===laps[1].n?laps[0].n:''}
          onChange={e=>change(pace.map(p=>p.laps.find(l=>l.n===+e.target.value)!))}>
          <option value="" disabled>{t('Выбрать один круг для обоих','Select the same lap for both')}</option>
          {common.map(l=><option key={l.n} value={l.n}>{t('Оба · круг','Both · lap')} {l.n}</option>)}
        </select>
        <div className="pair">{laps.map((lap,i)=>{
          const p=pace[i],tyre=p.stints.find(s=>s.first<=lap.n && s.last>=lap.n)
          return <div key={i} style={{borderColor:colors[i]}}>
            <strong style={{color:colors[i]}}>{drivers[i].code}</strong>
            <select disabled={busy} value={lap.n} aria-label={`${t('Круг','Lap')} ${drivers[i].code}`} onChange={e=>change(laps.map((l,n)=>n===i?p.laps.find(a=>a.n===+e.target.value)!:l))}>
              {p.laps.map(l=><option key={l.n} value={l.n}>№{l.n} · {time(l.seconds)}</option>)}
            </select>
            <small>{compound(tyre?.tyre)} {lap.out?t('· выезд','· out lap'):p.pits.some(s=>s.n===lap.n)?t('· пит-стоп','· pit stop'):''}</small>
            <p>{t('Средняя','Average')}: {(p.length*3.6/lap.seconds).toFixed(2)} {kmh}</p>
            <small>{t('Точка замера','Speed trap')}: {lap.trap??'—'} {kmh}</small>
          </div>
        })}</div>
        {['S1','S2','S3',t('Круг','Lap')].map((label,i)=>{
          const [a,b]=laps.map(l=>i===3?l.seconds:l.sectors[i])
          return <div className="row" key={label}><strong>{a?.toFixed(3)??'—'}</strong>
            <small>{label} · {a && b && a!==b?`${drivers[a<b?0:1].code} −${Math.abs(a-b).toFixed(3)} ${sec}`:'—'}</small>
            <strong>{b?.toFixed(3)??'—'}</strong></div>
        })}
      </section>
    </>}
    {!traces.length && (!pace.length||!strategy) && <section>
      <button disabled={busy} onClick={()=>void load()}>{busy?t('Загружаем OpenF1…','Loading OpenF1…'):pace.length?t('▶ Ghost Race и сравнение датчиков','▶ Ghost Race and sensor comparison'):t('Загрузить темп, шины и пит-стопы','Load pace, tyres and pit stops')}</button>
      {error && <p role="alert">{error}</p>}
    </section>}
    {!!traces.length && !strategy && <>
      <GhostRace year={year} laps={laps} race={race} drivers={drivers} colors={colors} traces={traces} length={pace[0].length}/>
      <Sensors race={race} drivers={drivers} colors={colors} traces={traces} length={pace[0].length}/>
    </>}
    {!!laps.length && <section>
      <h2>{t('Разбор','Analysis')} · {drivers[0].code} / {drivers[1].code}</h2>
      <InsightPanel key={`${strategy}:${laps[0].n}:${laps[1].n}:${traces.length}`} plan={{
        season:year,round,left:drivers[0].id,right:drivers[1].id,leftLap:laps[0].n,rightLap:laps[1].n,sensors:!strategy&&!!traces.length,focus:strategy?'strategy':'telemetry'
      }}/>
    </section>}
  </>
}

export default function Telemetry(props:Options){
  const {drivers,eligible,choose,colors,race}=props
  if(drivers.length<2)return <p>{t('Нет пары участников','No driver pair available')}</p>
  return <div className="telemetry">
    <section>
      <div className="pair">{drivers.map((d,i)=><div key={i} style={{borderColor:colors[i]}}>
        <strong style={{color:colors[i]}}>{d.code}</strong>
        <select aria-label={`${t('Пилот','Driver')} ${i+1}`} value={d.id} onChange={e=>choose(i,e.target.value)}>
          {eligible.map(p=><option key={p.id} value={p.id}>{person(p.name)}</option>)}
        </select>
      </div>)}</div>
      <small>{t('Средняя скорость на лучшем круге гонки','Average speed on fastest race lap')}</small>
      <div className="legend">{drivers.map((d,i)=><strong key={i} style={{color:colors[i]}}>{d.code} · {race.speeds[d.id]??'—'} {kmh}</strong>)}</div>
    </section>
    <Details key={drivers.map(d=>d.id).join()} {...props}/>
  </div>
}
