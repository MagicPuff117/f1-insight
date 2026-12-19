import {useEffect,useRef,useState} from 'react'
import {api,type ChatContext,type ChatReply,type Proposal,type Saved,type ToolNavigation} from '../../packages/api/client'
import {t} from './locale'
import {Sources} from './Sources'
import './assistant.css'

const labels={
  find_final_race:t('Календарь','Calendar'),
  filter_results:t('Протокол гонки','Race classification'),
  compare_drivers:t('Зачёт пилотов','Driver standings'),
  compare_laps:t('Темп и стратегия','Pace and strategy'),
  search_rules:t('Поиск по регламенту','Regulation search'),
  save_comparison:t('Новое сравнение','New comparison'),
  update_comparison:t('Изменение сравнения','Update comparison')
}
const navigationLabels:Record<string,string>={
  weekend:t('Открыть этап','Open round'),results:t('Открыть протокол','Open results'),
  drivers:t('Открыть сравнение','Open comparison'),strategy:t('Открыть стратегию','Open strategy'),
  telemetry:t('Открыть телеметрию','Open telemetry'),rules:t('Открыть правила','Open rules'),
  calendar:t('Открыть календарь','Open calendar')
}
type Turn={question:string;context:string;contextKey:string;reply?:ChatReply;proposal?:Proposal;error?:string}

function describe({season,round,drivers,laps}:ChatContext){
  return [season,round&&`${t('Этап','Round')} ${round}`,drivers.join(' / '),
    laps.length?`${t('Круги','Laps')} ${laps.join(' / ')}`:''].filter(Boolean).join(' · ')
}

function savedNavigation(item:Saved):ToolNavigation{
  return {view:item.view??(item.round?(item.laps.length===2?'telemetry':'weekend'):'drivers'),
    season:item.season,round:item.round,drivers:item.drivers,laps:item.laps}
}

function Confirm({proposal,refresh,onSaved}:{proposal:Proposal;refresh:()=>void;onSaved?:()=>void}){
  const [busy,wait]=useState(false)
  const [result,set]=useState('')
  async function decide(confirm:boolean){
    wait(true)
    try{
      const {saved}=await api.decide(proposal.token,confirm)
      set(saved?t('Сохранено','Saved'):t('Отменено','Cancelled'))
      if(saved){refresh();onSaved?.()}
    }catch(e){set((e as Error).message)}finally{wait(false)}
  }
  return <div className="finding">
    {proposal.before&&<p>{t('Было','Before')}: {describe(proposal.before)}</p>}
    <p>{proposal.before?t('Станет','After'):t('Сохранить','Save')}: {describe(proposal.after)}</p>
    {result?<strong role="status">{result}</strong>:<div className="turns">
      <button disabled={busy} onClick={()=>decide(true)}>{t('Подтвердить','Confirm')}</button>
      <button disabled={busy} onClick={()=>decide(false)}>{t('Отменить','Cancel')}</button>
    </div>}
  </div>
}

export function Assistant({context:page,onNavigate}:{context:ChatContext;onNavigate:(target:ToolNavigation)=>void}){
  const isCompact=()=>window.matchMedia('(max-width: 979px)').matches
  const history=useRef<HTMLDivElement>(null)
  const [turns,setTurns]=useState<Turn[]>([])
  const [question,edit]=useState('')
  const [continueChat,follow]=useState(false)
  const [items,setItems]=useState<Saved[]>([])
  const [target,pick]=useState('')
  const [problem,fail]=useState('')
  const [historyOpen,showHistory]=useState(()=>!isCompact())
  const [optionsOpen,showOptions]=useState(()=>!isCompact())
  const current=items.find(i=>i.id===target)
  const context:ChatContext=current?{season:current.season,view:current.view,drivers:current.drivers,round:current.round,laps:current.laps}:page
  async function refresh(){
    try{setItems(await api.saved());fail('')}catch(e){fail((e as Error).message)}
  }
  useEffect(()=>{void refresh()},[])
  const last=turns.at(-1)
  const busy=!!last&&!last.reply&&!last.error&&!last.proposal
  const {laps}=context
  const label=describe(context)
  const contextKey=`${current?.id??'page'}:${context.view??''}:${label}`
  const canContinue=last?.contextKey===contextKey&&!!last.reply&&!busy
  const previous=canContinue&&continueChat?last.question:undefined
  const examples=[
    laps.length?t('Сравни выбранные круги и стратегию','Compare the selected laps and strategy'):
      t('Сравни Антонелли и Ферстаппена по очкам','Compare Antonelli and Verstappen on points'),
    t('Кто выиграл последнюю гонку сезона?','Who won the last race of the season?'),
    t('Сравни 36-й круг Антонелли и Ферстаппена на финальном этапе','Compare lap 36 of Antonelli and Verstappen in the final round'),
    t('В 2026 году обязательны два пит-стопа в сухой гонке?','Are two pit stops mandatory in a dry race in 2026?')
  ]
  useEffect(()=>{
    if(history.current)history.current.scrollTop=history.current.scrollHeight
  },[turns,historyOpen])
  useEffect(()=>{follow(false)},[contextKey])
  function collapseCompact(){
    if(isCompact()){showHistory(false);showOptions(false)}
  }
  function revealConversation(){
    if(isCompact()){showHistory(true);showOptions(false)}
  }
  function navigate(target:ToolNavigation){
    pick('');follow(false);collapseCompact();onNavigate(target)
  }
  function selectSaved(id:string){
    pick(id);follow(false)
    const item=items.find(i=>i.id===id)
    if(item){collapseCompact();onNavigate(savedNavigation(item))}
  }
  async function send(){
    if(busy||!question.trim())return
    revealConversation()
    const turn:Turn={question:question.trim(),context:label,contextKey}
    const past=turns.slice(-11)
    setTurns([...past,turn]);edit('');follow(false)
    try{
      const reply=await api.chat({...context,target:current?.id,public:true,question:turn.question,previous})
      setTurns([...past,{...turn,reply}])
    }catch(e){
      setTurns([...past,{...turn,error:(e as Error).message}])
      edit(turn.question)
    }
  }
  async function propose(){
    revealConversation()
    const turn={question:current?t('Заменить выбором страницы','Replace with page selection'):t('Сохранить выбор страницы','Save page selection'),
      context:describe(page),contextKey:`page:${describe(page)}`}
    const past=turns.slice(-11)
    setTurns([...past,turn])
    try{
      const proposal=await api.propose({...page,target:current?.id})
      setTurns([...past,{...turn,proposal}])
    }catch(e){setTurns([...past,{...turn,error:(e as Error).message}])}
  }
  return <aside className={`engineer${historyOpen?' historyOpen':''}`} aria-labelledby="engineer-title">
    <div className="legend engineerHead">
      <strong id="engineer-title"><span>///</span> {t('Гоночный инженер','Race engineer')}</strong>
      <button disabled={busy} onClick={()=>{setTurns([]);edit('');pick('')}}>{t('Сначала','Reset')}</button>
      <button aria-expanded={historyOpen} aria-controls="engineer-conversation"
        onClick={()=>showHistory(!historyOpen)}>{historyOpen?t('Скрыть','Hide'):t('История','History')}</button>
    </div>
    <div className="contextSummary">
      <small>{current?t('Контекст: сохранённое сравнение','Context: saved comparison'):t('Контекст: текущая страница','Context: current page')} · {label}</small>
      <button aria-expanded={optionsOpen} aria-controls="engineer-context" onClick={()=>showOptions(!optionsOpen)}>
        {t('Контекст','Context')}</button>
    </div>
    {optionsOpen&&<div className="contextControls" id="engineer-context">
      <small>{t('Мои сравнения','My comparisons')} · {items.length}</small>
      <select aria-label={t('Мои сравнения','My comparisons')} disabled={busy} value={target} onChange={e=>selectSaved(e.target.value)}>
        <option value="">{t('Страница','Page')} · {describe(page)}</option>
        {items.map(item=><option key={item.id} value={item.id}>{describe(item)}</option>)}
      </select>
      <small>{current?t('Выбор восстановит раздел, сезон, пилотов, этап и круги.','Selection restores the section, season, drivers, round and laps.'):
        t('Можно сохранить текущую пару или выбрать сохранённую для перехода.','Save this pair or select a saved one to restore it.')}</small>
      {page.drivers.length===2&&<button disabled={busy||!!current&&current.view===page.view&&describe(page)===label} onClick={propose}>
        {current?t('Заменить выбором страницы','Replace with page selection'):t('Сохранить выбор страницы','Save page selection')}</button>}
      {problem&&<small role="alert">{problem}</small>}
    </div>}
    <div className="conversation" id="engineer-conversation" ref={history} role="log" aria-live="polite">
      {!turns.length&&<>
        <p>{t('Найду финальный этап, проверю результаты и сравню пилотов или круги.','I can find the season finale, check results and compare drivers or laps.')}</p>
        {examples.map(q=><button key={q} onClick={()=>edit(q)}>{q} ↗</button>)}
      </>}
      {turns.map(({question,context,reply,error,proposal},i)=><div key={i}>
        <p className="question">{question}<br/><small>{context}</small></p>
        {reply?.steps.map((s,j)=><div className="finding" key={j}>
          <small>{j+1} · {labels[s.tool]} · {s.proposal?t('Ожидает решения','Review'):s.tool==='compare_laps'?'OpenF1':s.tool==='search_rules'?'FIA 2026':'Jolpica'} {s.error?'×':''}</small>
          {s.proposal&&<Confirm key={s.proposal.token} proposal={s.proposal} refresh={refresh} onSaved={collapseCompact}/>}
          {s.sources&&<Sources items={s.sources}/>}
          {s.evidence&&<p>{s.evidence}</p>}
          {s.navigation&&<button type="button" className="toolLink" onClick={()=>navigate(s.navigation!)}>
            {navigationLabels[s.navigation.view]??t('Открыть данные','Open data')} →</button>}
        </div>)}
        {proposal?<Confirm key={proposal.token} proposal={proposal} refresh={refresh} onSaved={collapseCompact}/>:<p>{error??reply?.answer??t('Проверяю данные…','Checking data…')}</p>}
      </div>)}
    </div>
    <form onSubmit={e=>{e.preventDefault();void send()}}>
      {canContinue&&<button type="button" className="continueChip" aria-pressed={continueChat} onClick={()=>follow(!continueChat)}>
        {t('Продолжить предыдущий вопрос','Follow up on the previous question')}</button>}
      <div className="askRow">
        <textarea disabled={busy} maxLength={400} rows={2} value={question}
          aria-label={t('Вопрос инженеру','Question for the engineer')}
          placeholder={t('Спросите о гонке…','Ask about a race…')}
          onChange={e=>edit(e.target.value)}/>
        <button disabled={busy||!question.trim()} aria-label={t('Отправить вопрос в GigaChat','Send question to GigaChat')}>{t('Спросить','Ask')} →</button>
      </div>
      <small className="cloudNotice">{previous?
        t('В GigaChat уйдут оба вопроса и выбранные данные. Без личных данных.','GigaChat will receive both questions and selected data. Do not include personal data.'):
        t('В GigaChat уйдут вопрос и выбранные данные. Без личных данных.','GigaChat will receive your question and selected data. Do not include personal data.')}</small>
    </form>
  </aside>
}
