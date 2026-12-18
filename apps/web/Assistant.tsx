import {useEffect,useRef,useState} from 'react'
import {api,type ChatContext,type ChatReply,type Proposal,type Saved} from '../../packages/api/client'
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
type Turn={question:string;context:string;reply?:ChatReply;proposal?:Proposal;error?:string}

function describe({season,round,drivers,laps}:ChatContext){
  return [season,round&&`${t('Этап','Round')} ${round}`,drivers.join(' / '),
    laps.length?`${t('Круги','Laps')} ${laps.join(' / ')}`:''].filter(Boolean).join(' · ')
}

function Confirm({proposal,refresh}:{proposal:Proposal;refresh:()=>void}){
  const [busy,wait]=useState(false)
  const [result,set]=useState('')
  async function decide(confirm:boolean){
    wait(true)
    try{
      const {saved}=await api.decide(proposal.token,confirm)
      set(saved?t('Сохранено','Saved'):t('Отменено','Cancelled'))
      if(saved)refresh()
    }catch(e){set((e as Error).message)}finally{wait(false)}
  }
  return <div className="finding">
    {proposal.before&&<p>{t('Было','Before')}: {describe(proposal.before)}</p>}
    <p>{proposal.before?t('Станет','After'):t('Сохранить','Save')}: {describe(proposal.after)}</p>
    {result?<strong>{result}</strong>:<div className="turns">
      <button disabled={busy} onClick={()=>decide(true)}>{t('Подтвердить','Confirm')}</button>
      <button disabled={busy} onClick={()=>decide(false)}>{t('Отменить','Cancel')}</button>
    </div>}
  </div>
}

export function Assistant({context:page}:{context:ChatContext}){
  const panel=useRef<HTMLDialogElement>(null)
  const history=useRef<HTMLDivElement>(null)
  const [turns,setTurns]=useState<Turn[]>([])
  const [question,edit]=useState('')
  const [allowed,allow]=useState(false)
  const [continueChat,follow]=useState(false)
  const [items,setItems]=useState<Saved[]>([])
  const [target,pick]=useState('')
  const [problem,fail]=useState('')
  const current=items.find(i=>i.id===target)
  const context:ChatContext=current?{season:current.season,drivers:current.drivers,round:current.round,laps:current.laps}:page
  async function refresh(){
    try{setItems(await api.saved());fail('')}catch(e){fail((e as Error).message)}
  }
  const last=turns.at(-1)
  const busy=!!last&&!last.reply&&!last.error&&!last.proposal
  const {laps}=context
  const label=describe(context)
  const canContinue=last?.context===label&&!!last.reply&&!busy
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
  },[turns])
  async function send(){
    if(!allowed||busy||!question.trim())return
    const turn:Turn={question:question.trim(),context:label}
    const past=turns.slice(-11)
    setTurns([...past,turn]);edit('');allow(false)
    try{
      const reply=await api.chat({...context,target:current?.id,public:true,question:turn.question,previous})
      follow(reply.status==='clarify')
      setTurns([...past,{...turn,reply}])
    }catch(e){
      setTurns([...past,{...turn,error:(e as Error).message}])
      edit(turn.question)
    }
  }
  async function propose(){
    const turn={question:current?t('Заменить выбором страницы','Replace with page selection'):t('Сохранить выбор страницы','Save page selection'),context:describe(page)}
    const past=turns.slice(-11)
    setTurns([...past,turn])
    try{
      const proposal=await api.propose({...page,target:current?.id})
      setTurns([...past,{...turn,proposal}])
    }catch(e){setTurns([...past,{...turn,error:(e as Error).message}])}
  }
  return <>
    <button className="askF1" onClick={()=>{panel.current?.showModal();void refresh()}}>✦ {t('Спросить инженера','Ask the engineer')}</button>
    <dialog className="engineer" ref={panel} aria-labelledby="engineer-title">
      <div className="legend">
        <strong id="engineer-title"><span>///</span> {t('Гоночный инженер','Race engineer')}</strong>
        <button disabled={busy} onClick={()=>{setTurns([]);edit('');allow(false);pick('')}}>{t('Сначала','Reset')}</button>
        <button aria-label={t('Закрыть','Close')} onClick={()=>panel.current?.close()}>✕</button>
      </div>
      <div>
        <small>{t('Мои сравнения','My comparisons')} · {items.length}</small>
        <select aria-label={t('Мои сравнения','My comparisons')} disabled={busy} value={target} onChange={e=>{pick(e.target.value);allow(false);follow(false)}}>
          <option value="">{t('Страница','Page')} · {describe(page)}</option>
          {items.map(item=><option key={item.id} value={item.id}>{describe(item)}</option>)}
        </select>
        {page.drivers.length===2&&<button disabled={busy||!!current&&describe(page)===label} onClick={propose}>
          {current?t('Заменить выбором страницы','Replace with page selection'):t('Сохранить выбор страницы','Save page selection')}</button>}
        {problem&&<small role="alert">{problem}</small>}
      </div>
      <div className="conversation" ref={history} aria-live="polite">
        {!turns.length&&<>
          <p>{t('Найду финальный этап, проверю результаты и сравню пилотов или круги.','I can find the season finale, check results and compare drivers or laps.')}</p>
          {examples.map(q=><button key={q} onClick={()=>{edit(q);allow(false)}}>{q} ↗</button>)}
        </>}
        {turns.map(({question,context,reply,error,proposal},i)=><div key={i}>
          <p className="question">{question}<br/><small>{context}</small></p>
          {reply?.steps.map((s,j)=><div className="finding" key={j}>
            <small>{j+1} · {labels[s.tool]} · {s.proposal?t('Ожидает решения','Review'):s.tool==='compare_laps'?'OpenF1':s.tool==='search_rules'?'FIA 2026':'Jolpica'} {s.error?'×':''}</small>
            {s.proposal&&<Confirm key={s.proposal.token} proposal={s.proposal} refresh={refresh}/>}
            {s.sources&&<Sources items={s.sources}/>}
            {s.evidence&&<p>{s.evidence}</p>}
          </div>)}
          {proposal?<Confirm key={proposal.token} proposal={proposal} refresh={refresh}/>:<p>{error??reply?.answer??t('Проверяю данные…','Checking data…')}</p>}
        </div>)}
      </div>
      <form onSubmit={e=>{e.preventDefault();void send()}}>
        {canContinue&&<label><input type="checkbox" checked={continueChat} onChange={e=>{follow(e.target.checked);allow(false)}}/>
          {t('Продолжить предыдущий вопрос','Follow up on the previous question')}</label>}
        <textarea disabled={busy} maxLength={400} rows={2} value={question}
          aria-label={t('Вопрос инженеру','Question for the engineer')}
          placeholder={t('Спросите о гонке…','Ask about a race…')}
          onChange={e=>{edit(e.target.value);allow(false)}}/>
        <label><input type="checkbox" checked={allowed} disabled={busy} onChange={e=>allow(e.target.checked)}/>
          {previous?t('Оба вопроса публичные. Отправить этот и предыдущий с выбором страницы в GigaChat.','Both questions are public. Send this and the previous question with page selections to GigaChat.'):
            t('Вопрос публичный. Отправить его с выбором страницы в GigaChat.','This question is public. Send it with page selections to GigaChat.')}</label>
        <button disabled={busy||!allowed||!question.trim()}>{t('Спросить','Ask')} →</button>
      </form>
    </dialog>
  </>
}
