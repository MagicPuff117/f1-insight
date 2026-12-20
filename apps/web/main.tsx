import {useCallback,useEffect,useRef,useState,lazy,Suspense} from 'react'
import {createRoot} from 'react-dom/client'
import {api,type Driver,type Season,type Analysis,type Team,type Session,type ChatContext,type ToolNavigation} from '../../packages/api/client'
import './style.css'
import './atlas.css'
import './theme.css'
import Atlas from './Atlas'
import {city,fmt,gp,pad,person,ru,t,toggleLanguage,track} from './locale'
import {Circuit} from './Circuit'
import {Assistant} from './Assistant'
import {Account,HomeLink} from './Account'
import {Theme} from './Theme'

const Weekend = lazy(()=>import('./Weekend'))
const News = lazy(()=>import('./News').then(m=>({default:m.News})))
const Rules = lazy(()=>import('./Rules'))
const Telemetry = lazy(()=>import('./Telemetry'))

const teamColors:Record<string,string> = {
  mercedes:'#00D7B6', ferrari:'#ED1131', mclaren:'#F47600', red_bull:'#4781D7',
  aston_martin:'#229971', alpine:'#00A1E8', williams:'#1868DB', rb:'#6C98FF',
  haas:'#9C9FA2', audi:'#F50537', cadillac:'#909090', sauber:'#52E252'
}
function driverColors(drivers:Driver[]){
  const colors=drivers.map(d=>teamColors[d.teamId]??'#cbd2de')
  if(colors.length===2 && colors[0]===colors[1]){
    colors[1]=`color-mix(in srgb, ${colors[0]} 38%, white)`
  }
  return colors
}
function Gap({drivers, result}: {drivers: Driver[], result?: Analysis}) {
  const [a,b] = drivers
  const gaps = a.history.map((v,i)=>Math.abs(v-b.history[i]))
  const peak = Math.max(...gaps)
  const last = gaps[gaps.length-1]
  const shrank = gaps.some((gap,i)=>i>0 && gap<gaps[i-1])
  const conflict = shrank && /(?:разрыв|отрыв|преимущество)\s+(?:только|неуклонно|постоянно)\s+(?:рос|увеличивал)/iu.test(result?.analysis ?? '')
  return <div className="gap">
    <small>{t('ПО ДАННЫМ ГРАН-ПРИ И СПРИНТОВ','GRANDS PRIX AND SPRINTS')}</small>
    <p>{t('Разница на последнем этапе','Final gap')} — <b>{last} {t('очк.','pts')}</b>
      {peak>last && t(` Максимум — ${peak} после этапа №${gaps.indexOf(peak)+1}. С тех пор разрыв сократился на ${peak-last}.`,` Peak: ${peak} after round ${gaps.indexOf(peak)+1}. The gap then narrowed by ${peak-last}.`)}
    </p>
    {conflict && <p className="warning">В комментарии ИИ есть ошибка: разрыв между пилотами не рос непрерывно.</p>}
  </div>
}

function Chart({drivers, calendar,round,select,open}: {drivers: Driver[], calendar:Season['calendar'];round:number;select:(n:number)=>void;open:()=>void}) {
  const colors=driverColors(drivers)
  const [speed,metric]=useState(false)
  const rounds=calendar.map(gp)
  const series=drivers.map(d=>speed?calendar.map(r=>r.speeds[d.id]):d.history)
  const values=series.flat().filter(Number.isFinite)
  const max = Math.max(1,...values)
  const min = speed?Math.max(0,Math.min(max,...values)-5):0
  const x = (n: number) => 10 + 610 * (n + 1) / rounds.length
  const y = (v: number) => 218 - 195 * (v-min) / (max-min)
  const title=speed?t('Средняя скорость на лучшем круге','Average speed on fastest lap'):t('Очки по этапам','Points by round')
  return <section>
    <h2>{title}</h2>
    <div className="modes sessions">
      <button onClick={()=>metric(false)} aria-pressed={!speed}>{t('Очки','Points')}</button>
      <button onClick={()=>metric(true)} aria-pressed={speed}>{t('Скорость, км/ч','Speed, km/h')}</button>
    </div>
    <div className="legend">{drivers.map((d,i) => <strong key={i} style={{color:colors[i]}}>{d.code} · {series[i][round]??'—'}</strong>)}</div>
    <svg viewBox="0 0 640 235" aria-label={title} onClick={e=>{
      const x=new DOMPoint(e.clientX,e.clientY).matrixTransform(e.currentTarget.getScreenCTM()!.inverse()).x
      select(Math.max(0,Math.min(rounds.length-1,Math.round((x-10)/610*rounds.length)-1)))
    }}>
      {[0,1,2,3,4].map(i => <path key={i} d={`M10 ${218-i*49}h610`} stroke="var(--border)" strokeDasharray="5 5"/>)}
      <path d={`M${x(round)} 10V220`} stroke="var(--border-strong)"/>
      {series.map((line,i) => <g key={i} stroke={colors[i]}>
        <polyline fill="none" strokeWidth="4" strokeLinejoin="round"
          points={(speed?'':'10,218 ')+line.flatMap((v,n) => Number.isFinite(v)?[`${x(n)},${y(v)}`]:[]).join(' ')}/>
        {line.map((v,n)=>Number.isFinite(v)&&<circle key={n} cx={x(n)} cy={y(v)} r={n===round?7:2} strokeWidth="3" fill="var(--surface-raised)"/>)}
      </g>)}
    </svg>
    <input type="range" min="0" max={rounds.length-1} value={round} aria-label={t('Этап','Round')} onChange={e=>select(+e.target.value)}/>
    <button onClick={open}>{pad(round+1)} · {rounds[round]} →</button>
  </section>
}

function Constructors({teams,drivers}: {teams: Team[];drivers:Driver[]}) {
  return <section>
    <h2>{t('Кубок конструкторов','Constructors’ championship')}</h2>
    {teams.map(team=><details key={team.name} className="team">
      <summary className="driver">
      <small>{String(team.position).padStart(2,'0')}</small>
      <div>{team.name} ▾<small>{t('Победы','Wins')}: {team.wins}</small>
        <div className="points" style={{width:`${100*team.points/Math.max(1,teams[0].points)}%`}}/>
      </div>
      <b>{team.points}</b>
      </summary>
      <div className="roles">
        {Object.entries(team.scores).sort((a,b)=>b[1]-a[1]).map(([id,points])=><div key={id} className="row">
          {person(drivers.find(d=>d.id===id)?.name??id)}<strong>{points} {t('очк.','pts')}</strong></div>)}
        {team.leadership && <>
          <p>{t('Руководитель на финише сезона','Team principal at season end')} · <b>{team.leadership.principal.replace('(обязанности руководителя)',t('(обязанности руководителя)','(acting)'))}</b></p>
          {team.leadership.other && <p>{ru?team.leadership.other:team.leadership.otherEn}</p>}
          {team.leadership.note && <p className="note">{ru?team.leadership.note:team.leadership.noteEn}</p>}
          <a href={team.leadership.source} target="_blank" rel="noreferrer">Formula 1 ↗</a>
        </>}
      </div>
    </details>)}
  </section>
}

type NavigationRequest=ToolNavigation & {id:number}
type RuleRequest={id:number;query?:string;ref?:string}
const viewTabs={calendar:0,drivers:1,teams:2,news:3,weekend:4,results:4,telemetry:4,strategy:4,rules:5} as const
const raceModes={weekend:0,results:1,telemetry:2,strategy:3} as const
function pageTop(){
  document.getElementById('page-content')?.scrollTo(0,0)
  window.scrollTo(0,0)
}

function Dashboard({data,tab,go,onContext,navigation,consumeNavigation,ruleRequest}: {
  data:Season;tab:number;go:(n:number)=>void;onContext:(context:ChatContext)=>void;
  navigation?:NavigationRequest;consumeNavigation:(id:number)=>void;ruleRequest?:RuleRequest
}) {
  const tabs = [t('Гонки','Races'),t('Пилоты','Drivers'),t('Команды','Teams'),t('Новости','News')]
  const [index,select]=useState(0)
  const [mode,view]=useState(0)
  const [laps,setLaps]=useState<number[]>([])
  const [restoreLaps,setRestoreLaps]=useState<{id:number;laps:number[];ghost?:boolean}>()
  const [protocol,setProtocol]=useState<{id:number;session?:Session['code'];position?:number}>()
  const race=data.calendar[index]
  const eligible=data.drivers.filter(d=>race.participants.includes(d.id))
  const [pair, update] = useState([0,1])
  const [result, show] = useState<Analysis>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const drivers = pair.map(i=>data.drivers[i])
  const colors=driverColors(drivers)
  const raceDrivers=[...new Set([...drivers.filter(d=>eligible.includes(d)),...eligible])].slice(0,2)
  const contextView=(tab===4?(['weekend','results','telemetry','strategy'][mode]):(['calendar','drivers','teams','news','calendar','rules'][tab])) as ChatContext['view']
  const contextDrivers=(tab===1?drivers:tab===4&&mode>=2?raceDrivers:[]).map(d=>d.code)
  const contextLaps=tab===4&&mode>=2?laps:[]
  useEffect(()=>onContext({season:tab===5?2026:data.year,view:contextView,round:tab===4?race.round:undefined,
    drivers:contextDrivers,laps:contextLaps}),[onContext,tab,data.year,contextView,race.round,contextDrivers.join(),contextLaps.join()])
  useEffect(()=>{
    if(!navigation||(navigation.view!=='rules'&&navigation.season!==data.year))return
    const target=navigation
    if(target.round){
      const selected=data.calendar.findIndex(r=>r.round===target.round)
      if(selected>=0)select(selected)
    }
    if(target.drivers?.length===2){
      const selected=target.drivers.map(code=>data.drivers.findIndex(d=>d.code===code))
      if(selected.every(i=>i>=0))update(selected)
    }
    setLaps(target.laps??[])
    setRestoreLaps(target.laps?.length===2?{id:target.id,laps:target.laps}:undefined)
    setProtocol(target.view==='results'?{id:target.id,session:target.session,position:target.position}:undefined)
    go(viewTabs[target.view])
    if(target.view in raceModes)view(raceModes[target.view as keyof typeof raceModes])
    consumeNavigation(target.id)
    pageTop()
  },[navigation,data,go,consumeNavigation])
  function open(part:number){
    setProtocol(undefined);view(part);go(4);pageTop()
  }
  function raceChoose(slot:number,id:string){
    setRestoreLaps(undefined)
    const ids=raceDrivers.map(d=>d.id)
    if(ids[1-slot]===id)ids.reverse()
    else ids[slot]=id
    update(ids.map(id=>data.drivers.findIndex(d=>d.id===id)))
    show(undefined);fail('')
  }
  function choose(i: number, index: number) {
    setRestoreLaps(undefined)
    show(undefined); fail('')
    update(pair.map((p,n)=>n===i ? index : p===index ? pair[i] : p))
  }
  async function analyze() {
    wait(true); fail(''); show(undefined)
    try {show(await api.compare({season:data.year,left:drivers[0].id,right:drivers[1].id}))}
    catch(e){fail((e as Error).message)}
    finally {wait(false)}
  }
  return <>
    <nav className="tabs">{tabs.map((name,i)=><button key={name} onClick={()=>go(i)} aria-pressed={tab===i||tab===4&&i===0}>{name}</button>)}</nav>
    <div className="screen" key={tab}>
    {tab===4?<button className="back" onClick={()=>go(0)}>← {t('Все этапы','All rounds')}</button>:
      <div className="kicker">{tab===3 ? t('ФОРМУЛА 1 / ПАДДОК','FORMULA 1 / PADDOCK') : tab===5?'FIA / 2026':`${t('СЕЗОН','SEASON')} ${data.year}  /  ${data.rounds.length} ${t('ЭТАПОВ','ROUNDS')}`}</div>}
    <h1>{[t('Календарь гонок','Race calendar'),t('Сравнение пилотов','Driver comparison'),t('Командный зачёт','Team standings'),t('Новости Формулы-1','Formula 1 news'),gp(race),t('Правила 2026','2026 rules')][tab]}<span>.</span></h1>
    <Suspense fallback={<p>{t('Загружаем раздел…','Loading…')}</p>}>
    {tab===0?<>
      {data.year===2026&&data.calendar.some(r=>r.round===23)&&<button className="ghostLaunch" onClick={()=>{
        select(data.calendar.findIndex(r=>r.round===23))
        update(['ANT','VER'].map(code=>data.drivers.findIndex(d=>d.code===code)))
        setRestoreLaps({id:Date.now(),laps:[36,36],ghost:true})
        open(2)
      }}>▶ Ghost Race · ANT / VER · {t('Абу-Даби, круг 36','Abu Dhabi, lap 36')}</button>}
      <Atlas races={data.calendar} year={data.year} index={index} select={select} open={()=>open(0)}/></>:
    tab===5 ? <Rules request={ruleRequest}/> : tab===4 ? <>
      <section className="spotlight">
        <Circuit key={race.circuit} race={race}/>
        <div><div className="kicker">{t('ЭТАП','ROUND')} {pad(race.round)} · {fmt(race.date)} · {city(race)}</div>
          <h2>{track(race)}</h2><small>{race.length?`${race.length/1000} ${t('км','km')}`:'—'} · {t('Кругов','Laps')}: {race.laps??'—'}</small>
        </div>
        <select aria-label={t('Этап','Round')} value={index} onChange={e=>{setProtocol(undefined);setRestoreLaps(undefined);select(+e.target.value)}}>{data.calendar.map((r,i)=><option key={i} value={i}>{pad(r.round)} · {city(r)}</option>)}</select>
      </section>
      <nav className="sessions modes">{[t('Уикенд','Weekend'),t('Результаты','Results'),t('Телеметрия','Telemetry'),t('Стратегия','Strategy')].map((s,i)=><button key={i} aria-pressed={mode===i} onClick={()=>{setProtocol(undefined);view(i)}}>{s}</button>)}</nav>
      {mode<2?<Weekend key={index+':'+mode} race={race} year={data.year} results={mode===1} focus={protocol} compare={id=>{raceChoose(0,id);view(2)}}/>:
        <Telemetry key={index} onLaps={setLaps} restore={restoreLaps} race={race} year={data.year} strategy={mode===3} drivers={raceDrivers} eligible={eligible} choose={raceChoose} colors={driverColors(raceDrivers)}/>}
    </> :
    tab===3 ? <News/> : tab===2 ? <Constructors teams={data.teams} drivers={data.drivers}/> : <div className="grid">
      <div>
        <section>
          <div className="pair">{drivers.map((d,i)=><div key={i} style={{borderColor:colors[i]}}>
            <b style={{color:colors[i]}}>{d.code}</b>
            <select disabled={busy} aria-label={`${t('Пилот','Driver')} ${i+1}`} value={pair[i]} onChange={e=>choose(i,+e.target.value)}>
              {data.drivers.map((p,n)=><option key={p.id} value={n}>{person(p.name)}</option>)}
            </select>
            <small>{d.team} · #{d.position}</small>
          </div>)}</div>
          {([[t('Очки','Points'),'points'],[t('Победы','Wins'),'wins'],[t('Подиумы','Podiums'),'podiums']] as const).map(([label,key])=>
            <div className="row" key={key}><b>{drivers[0][key]}</b><small>{label}</small><b>{drivers[1][key]}</b></div>)}
          <button onClick={()=>open(2)}>{t('Сравнить темп и шины','Compare pace and tyres')} · {city(race)} →</button>
        </section>
        <section className="ai">
          <h2>✦ {t('ИИ-аналитик','AI analyst')}</h2>
          <Gap drivers={drivers} result={result}/>
          {!result && <button onClick={analyze} disabled={busy}>{busy?t('Анализируем сезон…','Analysing season…'):t('Получить разбор →','Analyse season →')}</button>}
          <div aria-live="polite">{result && <><small>{result.model}</small><p>{result.analysis}</p></>}{error && <p>{error}</p>}</div>
        </section>
      </div>
      <div>
        <Chart drivers={drivers} calendar={data.calendar} round={index} select={select} open={()=>open(2)}/>
        <section>
          <h2>{t('Личный зачёт','Driver standings')}</h2>
          <div className="table">{data.drivers.map((d,i)=><div className="driver" key={d.id}>
            <small>{String(i+1).padStart(2,'0')}</small>
            <div style={{color:colors[pair.indexOf(i)]}}>{person(d.name)}<small>{d.team}</small></div>
            <b>{d.points}</b>
          </div>)}</div>
        </section>
      </div>
    </div>}
    </Suspense>
    {tab!==3 && tab!==5 && <footer><a href={data.source} target="_blank" rel="noreferrer">Jolpica F1 ↗</a> · OpenF1 · MultiViewer · Natural Earth · {t('Обновлено','Updated')} {fmt(data.updated,{dateStyle:'medium'})}</footer>}
    </div>
  </>
}

function App(){
  const [tab, go] = useState(0)
  const [years, list] = useState<number[]>([])
  const [year, change] = useState<number>()
  const [data, set] = useState<Season>()
  const [error, fail] = useState(false)
  const [page,setPage]=useState<ChatContext>({season:2026,view:'calendar',drivers:[],laps:[]})
  const [navigation,setNavigation]=useState<NavigationRequest>()
  const [ruleRequest,setRuleRequest]=useState<RuleRequest>()
  const requestId=useRef(0)
  const consumeNavigation=useCallback((id:number)=>setNavigation(current=>current?.id===id?undefined:current),[])
  useEffect(()=>{api.health().then(h=>{list(h.seasons); change(h.seasons[0])}).catch(()=>fail(true))},[])
  useEffect(()=>{
    if (!year) return
    let active = true
    set(undefined); fail(false)
    api.season(year).then(s=>active && set(s)).catch(()=>active && fail(true))
    return ()=>{active=false}
  },[year])
  function navigate(target:ToolNavigation){
    const id=++requestId.current
    if(target.view==='rules'){
      setRuleRequest({id,query:target.query,ref:target.ref})
      setPage({season:2026,view:'rules',drivers:[],laps:[]})
      setNavigation(undefined);go(5);pageTop()
      return
    }
    setRuleRequest(undefined)
    setPage({season:target.season,view:target.view,round:target.round,drivers:target.drivers??[],laps:target.laps??[]})
    setNavigation({...target,id})
    change(target.season)
  }
  function selectSeason(season:number){
    setNavigation(undefined);setRuleRequest(undefined)
    setPage({season,view:'calendar',drivers:[],laps:[]})
    change(season)
    if(tab===4)go(0)
  }
  return <main className="appShell">
    <header><HomeLink onHome={()=>{
      setNavigation(undefined);setRuleRequest(undefined);go(0);pageTop()
    }}/><nav>
      <button className="rulesLink" aria-pressed={tab===5} onClick={()=>{setRuleRequest(undefined);go(5)}}>☷ {t('Правила','Rules')} 2026</button>
      <button onClick={toggleLanguage} aria-label={t('Switch to English','Переключить на русский')}>{t('EN','RU')}</button>
      {tab!==3 && tab!==5 && <select aria-label={t('Сезон','Season')} value={year??''} onChange={e=>selectSeason(+e.target.value)}>{years.map(n=>
      <option key={n}>{n}</option>)}</select>}</nav></header>
    <div className="workspace">
      <div className="pageContent" id="page-content">
        {error ? <button onClick={()=>location.reload()}>{t('Не удалось загрузить данные · Повторить','Could not load data · Retry')}</button>
          : data ? <Dashboard key={data.year} data={data} tab={tab} go={go} onContext={setPage} navigation={navigation}
            consumeNavigation={consumeNavigation} ruleRequest={ruleRequest}/> : t('Загружаем чемпионат…','Loading championship…')}
      </div>
      <Assistant context={page} onNavigate={navigate}/>
    </div>
  </main>
}
createRoot(document.getElementById('root')!).render(<Theme><Account><App/></Account></Theme>)
