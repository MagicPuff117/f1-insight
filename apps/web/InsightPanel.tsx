import {useState} from 'react'
import {api,type Insight,type LapPair} from '../../packages/api/client'
import {compound,t,person} from './locale'
import {Sources} from './Sources'

export const docs = [
  ['Общие положения', 'a_general_provisions', '03', '2026-06-25'],
  ['Спортивный регламент', 'b_sporting', '09', '2026-10-01'],
  ['Технический регламент', 'c_technical', '21', '2026-10-19'],
  ['Финансы команд', 'd_financial_-_f1_teams', '08', '2026-10-01'],
  ['Финансы мотористов', 'e_financial_-_pu_manufacturers', '07', '2026-10-19'],
  ['Операционные правила', 'f_operational', '11', '2026-10-01']
]
export function pdf(index:number){
  const [,part,issue,date]=docs[index]
  return `https://www.fia.com/system/files/documents/fia_2026_f1_regulations_-_section_${part}_-_iss_${issue}_-_${date}.pdf`
}
const pages:Record<string,number>={'A2.2':9,'B2.1–B2.3':18,'B2.4.2':22,'B6.3.6':59,
  'B7.1–B7.2':63,'B7.2.1':64,'C2.3.3':11,'C5.2.3–6':64,'C5.2.7–10':64,'C16.1.2':164}

export function InsightPanel(props:{topic:string}|{plan:LapPair}){
  const [answer,set]=useState<Insight>()
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const plan='plan' in props?props.plan:null
  async function run(){
    wait(true);fail('')
    try {set(await ('plan' in props?api.analyzeLaps(props.plan):api.explain(props.topic)))}
    catch(e){fail((e as Error).message)}
    finally{wait(false)}
  }
  return <div className="insight" aria-live="polite">
    <small>{plan?'OpenF1':answer?.model??('topic' in props&&props.topic==='B6.3.6'?'FIA':'GigaChat 4')} · {plan?
      `${t('Круги','Laps')} ${plan.leftLap} / ${plan.rightLap} · ${plan.focus==='strategy'?t('шины и пит-стопы','tyres and stops'):t('секторы и скорость','sectors and speed')}${plan.sensors?t(' + датчики',' + sensors'):''}`:t('По справочнику FIA 2026','Based on the 2026 FIA guide')}</small>
    {!answer && <button disabled={busy} onClick={run}>{busy?t('Анализируем…','Analysing…'):plan?.focus==='strategy'?t('✦ Сравнить стратегии','✦ Compare strategies'):plan?t('✦ Разобрать выбранные круги','✦ Analyse selected laps'):t('✦ Объяснить на примере','✦ Explain with an example')}</button>}
    {error && <p role="alert">{error}</p>}
    {answer && <>
      <p style={{whiteSpace:'pre-line'}}>{answer.analysis}</p>
      {answer.sources&&<Sources items={answer.sources}/>}
      {answer.commentary&&<><small>{answer.model} · {t('Комментарий инженера','Engineering insight')}</small><p>{answer.commentary}</p></>}
      {answer.evidence && <details open>
        <summary>{t('Проверить данные OpenF1','Check OpenF1 data')}</summary>
        {answer.pairedPace&&<p>{t('Общие круги на выбранных комплектах','Shared laps on selected tyres')}: {answer.pairedPace.numbers.join(', ')}<br/>
          {t('Медиана разницы за круг','Median lap advantage')}: {answer.pairedPace.faster?person(answer.pairedPace.faster):''} {answer.pairedPace.medianGap} {t('с','s')}</p>}
        {answer.evidence.map(d=><p key={d.name}>{person(d.name)} · №{d.lap} · {compound(d.compound)} · {t('пробег перед кругом','tyre age before lap')} ≈ {d.estimatedAgeBeforeLap??'—'} {t('кр.','laps')}
          {d.sensors && <><br/>{d.sensors.minimumKmh}–{d.sensors.peakKmh} {t('км/ч · газ','km/h · throttle')} 98–100%: {d.sensors.fullThrottleSamplePct??'—'}% {t('отсчётов · тормоз','samples · brake')}: {d.sensors.brakeSamplePct??'—'}% {t('отсчётов','samples')}</>}</p>)}
      </details>}
      {!answer.sources&&!!answer.refs.length && <small>{t('Контекст на конец сезона 2026','End-of-season 2026 context')}: {answer.refs.map(ref=>
        <a key={ref} href={pdf('ABC'.indexOf(ref[0]))+'#page='+pages[ref]} target="_blank" rel="noreferrer">{ref} ↗ </a>)}</small>}
    </>}
  </div>
}
