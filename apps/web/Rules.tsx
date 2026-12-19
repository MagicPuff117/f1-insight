import {useEffect,useState} from 'react'
import {api,type Source} from '../../packages/api/client'
import {Sources} from './Sources'

import {docs, pdf, InsightPanel} from './InsightPanel'
import {t,ru} from './locale'
const docNames=['General provisions','Sporting regulations','Technical regulations','Team finances','Power unit finances','Operational regulations']
const english:Record<string,string[]>={
  'C2.3.3':['What changed from 2025','The maximum wheelbase fell from 3.6 to 3.4 metres. Tyres are narrower. Active wings and a separate electrical Overtake mode replace DRS.',
    'The 1.6-litre V6 turbo remains. The electrical power limit rose from 120 to 350 kW. The MGU-H was removed. With a full grid, six cars drop out in each of the first two qualifying sessions instead of five.'],
  'C16.1.2':['Fuel and energy flow','FIA requires Advanced Sustainable fuel and certification of its components. That does not mean zero exhaust emissions.',
    'The fuel energy flow ceiling is 3,000 MJ/h. Additional limits apply at low engine speeds and partial load. This is separate from electrical ERS energy.'],
  'A2.2':['Race and Sprint points','A full Grand Prix awards 25, 18, 15, 12, 10, 8, 6, 4, 2 and 1 points to the top ten. No bonus for fastest lap. Sprint points go from 8 to 1 for the top eight. Drivers and teams both score. A driver can earn up to 33 points over a weekend.',
    'Full race points require 75% of scheduled distance. Reduced scales start at two laps, 25% and 50%. No points below 50% in a Sprint. Both formats require the leader to complete two consecutive full laps without SC or VSC.'],
  'B2.1–B2.3':['Sprint weekends','A standard weekend has three practice sessions, qualifying and a race. On Sprint weekends Friday features FP1 and SQ1–SQ3 (12, 10 and 8 minutes). Saturday has a roughly 100 km Sprint without a mandatory tyre change, then Grand Prix qualifying. Sunday is race day. Sprint results do not set the Grand Prix grid.'],
  'B2.4.2':['Qualifying: 22 → 16 → 10','With 22 cars in 2026, six are eliminated after Q1 (18 minutes) and six after Q2 (15 minutes). The final ten fight for pole over 13 minutes in Q3. Times reset between sessions. Penalties can change the grid.'],
  'B6.3.6':['Pirelli tyres and pit stops','Three slicks are selected from C1–C5 for each event. White Hard is the hardest selected, yellow Medium the middle and red Soft the softest. Soft is not necessarily C5. Green Intermediate is for damp tracks, blue Wet for heavy rain.',
    'Drivers must use at least two different slick compounds in the race, including a mandatory race specification, unless they use Intermediate or Wet tyres. Changes under a red flag can also affect strategy.'],
  'B7.1–B7.2':['Active aerodynamics and Overtake','Straight Mode adjusts front and rear wing elements in designated zones to reduce drag. It does not require proximity to another car.',
    'Overtake changes available electrical power. In the race it depends on the gap at the detection line and electronic authorisation. It is disabled under the Safety Car or in Low Grip conditions.'],
  'B7.2.1':['Circuit energy map','At least four weeks before the event, FIA communicates recharge and power limits, special sectors, the detection gap and detection and activation lines. Exceptional changes are possible even during an event.',
    'Teams choose where to deploy and recover energy. Using energy on corner exit may leave less available at the end of the straight. A speed drop at full throttle alone cannot establish battery depletion.'],
  'C5.2.7–10':['Hybrid power and ERS-K','The MGU-H was removed for 2026. The MGU-K helps accelerate the car and recovers kinetic energy under deceleration. Absolute ERS-K power is capped at 350 kW. The permitted difference between maximum and minimum charge on track is 4 MJ.',
    'The baseline recharge limit is 8.5 MJ per lap, subject to event, session and Overtake provisions. This is not battery capacity: energy can be used and recovered repeatedly over a lap.']
}
const article = 'https://www.formula1.com/en/latest/article/'
const topics = [
  ['Что изменилось с 2025 года','C2.3.3',11,
    'Машины стали компактнее: предельная колёсная база сократилась с 3,6 до 3,4 м. Шины стали уже. Вместо DRS появились активные крылья и отдельный электрический режим Overtake.',
    'Сохранился турбомотор V6 объёмом 1,6 л. Электрическая часть получила больший предел мощности: 350 вместо 120 кВт. MGU-H, связанную с турбиной, убрали. В квалификации при полном составе теперь выбывают по шесть, а не по пять машин.'],
  ['Топливо и расход энергии','C16.1.2',164,
    'В 2026 году FIA требует топливо категории Advanced Sustainable. Проверяется происхождение его компонентов. Это не означает отсутствия выбросов из выхлопной трубы.',
    'Подачу топлива ограничивают по потоку энергии. Общий верхний предел — 3000 МДж/ч, на низких оборотах и частичной нагрузке действуют дополнительные ограничения. Это не электрическая энергия ERS.'],
  ['Очки за гонку и спринт','A2.2',9,
    'За первые десять мест в Гран-при: 25, 18, 15, 12, 10, 8, 6, 4, 2 и 1. За быстрейший круг бонуса нет. В спринте первая восьмёрка получает от 8 до 1 очка. Очки идут и пилоту, и команде. Максимум за уикенд для пилота — 33.',
    'Полная шкала гонки действует от 75% дистанции лидера. Ниже — сокращённые шкалы с порогами в два круга, 25% и 50%. За спринт короче 50% очков нет. В обоих случаях лидер должен завершить хотя бы два полных круга подряд без SC и VSC.'],
  ['Когда проходит спринт','B2.1–B2.3',18,
    'Обычный этап: три тренировки, квалификация и гонка. В спринтерский уикенд в пятницу проводят FP1 и SQ1–SQ3 (12, 10 и 8 минут), в субботу — спринт примерно на 100 км без обязательной смены шин и отдельную квалификацию Гран-при. В воскресенье — гонка. Финиш спринта не задаёт стартовую решётку Гран-при.'],
  ['Квалификация: 22 → 16 → 10','B2.4.2',22,
    'В 2026 году при 22 машинах после Q1 (18 минут) и Q2 (15 минут) выбывают по шесть пилотов. В Q3 десять оставшихся борются за поул 13 минут. Время из предыдущего сегмента не переносится. Штрафы могут изменить стартовую позицию.'],
  ['Шины Pirelli и пит-стопы','B6.3.6',59,
    'Из пяти сликов C1–C5 на этап выбирают три. Белый Hard — самый жёсткий из выбранных, жёлтый Medium — средний, красный Soft — самый мягкий. Поэтому Soft не обязательно C5. Зелёный Intermediate — для влажного покрытия, синий Wet — для сильного дождя.',
    'В гонке нужно использовать минимум два разных состава сликов, включая минимум один обязательный гоночный. Исключение — если пилот использовал Intermediate или Wet. Смена комплекта под красным флагом тоже может изменить стратегию.'],
  ['Активная аэродинамика и Overtake','B7.1–B7.2',63,
    'Вместо прежнего DRS в 2026 году работают две разные системы. Straight Mode меняет положение элементов переднего и заднего крыльев в разрешённых зонах для снижения сопротивления. Для него не нужно догонять соперника.',
    'Overtake меняет доступную электрическую мощность. В гонке учитывается отставание на линии детекции, а разрешение приходит через электронику. При машине безопасности или в условиях Low Grip режим отключают.'],
  ['Энергетическая карта трассы','B7.2.1',64,
    'Не позднее чем за четыре недели до этапа FIA сообщает командам лимиты рекуперации, параметры мощности, участки с особыми ограничениями, порог отставания и линии детекции и активации. Возможны исключительные изменения даже по ходу этапа.',
    'Команда решает, где расходовать энергию, а где пополнять запас. На выходе из поворота энергия может помочь разгону, но её может не хватить в конце прямой. По падению скорости при полном газе нельзя однозначно определить разряд батареи.'],
  ['Гибридная установка и ERS-K','C5.2.7–10',64,
    'В 2026 году убрали MGU-H. Электрическая машина MGU-K помогает разгоняться и возвращает кинетическую энергию при замедлении. Абсолютный предел электрической мощности ERS-K — 350 кВт. Допустимая разница между максимальным и минимальным запасом энергии на трассе — 4 МДж.',
    'Базовый предел рекуперации — 8,5 МДж на круг, с оговорками для этапа, сессии и Overtake. Это энергия за круг, а не ёмкость батареи: за один круг её можно многократно расходовать и восполнять.']
] as const

function Power(){
  const [v,set]=useState(330)
  const normal=Math.max(0,Math.min(350,1800-5*v,6900-20*v))
  const attack=Math.max(0,Math.min(350,7100-20*v))
  return <section>
    <h2>{t('Предел ERS-K','ERS-K limit')} · {v} {t('км/ч','km/h')}</h2>
    <input type="range" min={200} max={360} aria-label={t('Скорость в км/ч','Speed in km/h')} value={v} onChange={e=>set(+e.target.value)}/>
    {[normal,attack].map((p,i)=><div key={i}>{i?'Overtake':t('Обычный режим','Normal mode')} · <b>{p} {t('кВт','kW')}</b>
      <div className="points" style={{width:`${100*p/350}%`,background:i?'var(--points-normal)':'var(--points-attack)'}}/></div>)}
    <small>{t('Базовые потолки по','Baseline limits under')} <a href={pdf(2)+'#page=64'} target="_blank" rel="noreferrer">C5.2.7–8 ↗</a>. {t('Без специальных ограничений участков и Low Grip. Это не замер мощности машины.','Excludes special sectors and Low Grip limits. Not measured car power.')}</small>
  </section>
}

export default function Rules({request}:{request?:{id:number;query?:string;ref?:string}}){
  const [q,set]=useState('')
  const [results,show]=useState<Source[]>()
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  async function search(query=q){
    if(!query.trim()||busy)return
    wait(true);fail('');show(undefined)
    try{show((await api.rules(query.trim())).sources)}
    catch(e){fail((e as Error).message)}
    finally{wait(false)}
  }
  useEffect(()=>{
    if(!request)return
    const query=request.query??request.ref??''
    set(query);show(undefined);fail('')
    if(query)void search(query)
  },[request?.id])
  const found=topics.map(([title,ref,page,...body])=>({
    name:ru?title:english[ref][0],ref,page,text:ru?body:english[ref].slice(1)
  })).filter(item=>[item.name,item.ref,...item.text].join(' ').toLowerCase().includes(q.trim().toLowerCase()))
  return <div className="grid rules">
    <section>
      <h2>{t('Как устроена Формула-1 в 2026 году','Formula 1 in 2026')}</h2>
      <small>{t('Справочник на конец сезона. На ранних этапах могли действовать другие редакции.','End-of-season guide. Earlier rounds may have used previous editions.')}</small>
      <form onSubmit={e=>{e.preventDefault();void search()}}>
        <input type="search" disabled={busy} maxLength={400} value={q} aria-label={t('Поиск по справочнику','Search guide')} placeholder={t('Например, шины или B7.2','Try tyres or B7.2')} onChange={e=>{set(e.target.value);show(undefined);fail('')}}/>
        <button disabled={busy||!q.trim()}>{t('Найти в документах FIA','Search FIA documents')} →</button>
      </form>
      <small>{t('Локальный поиск по статьям A–F без GigaChat','Local article search across A–F without GigaChat')}</small>
      <div aria-live="polite">
        {error&&<p>{error}</p>}
        {results&&(results.length?<Sources items={results}/>:<p>{t('Совпадений нет. Попробуйте номер статьи или английский термин.','No matches. Try an article number or an English term.')}</p>)}
      </div>
      {found.map(({name,ref,page,text})=><details key={`${ref}:${request?.ref===ref?request.id:0}`} className="rowRule" open={request?.ref===ref?true:undefined}>
        <summary>{name}</summary>
        {text.map(p=><p key={p}>{p}</p>)}
        {ref==='B2.1–B2.3' && <p>{t('Спринты 2026: 14 марта — Китай, 2 мая — Майами, 23 мая — Канада, 4 июля — Великобритания, 22 августа — Нидерланды, 10 октября — Сингапур.','2026 Sprints: 14 March China, 2 May Miami, 23 May Canada, 4 July Great Britain, 22 August Netherlands, 10 October Singapore.')}</p>}
        {ref==='C2.3.3' && <p><a href="https://www.formula1.com/en/page/2026-f1-regulations" target="_blank" rel="noreferrer">{t('Обзор изменений Formula 1','Formula 1 overview')} ↗</a></p>}
        {ref==='C16.1.2' && <p><a href={pdf(2)+'#page=64'} target="_blank" rel="noreferrer">{t('Поток энергии','Energy flow')} · C5.2.3–6 ↗</a></p>}
        {ref==='B7.2.1' && <p><a href="https://www.fia.com/system/files/decision-document/2026_abu_dhabi_grand_prix_-_competition_notes_-_circuit_map_pit_lane_drawing_emergency_exits_map_and_red_zone.pdf" target="_blank" rel="noreferrer">{t('Пример: линии Overtake и зоны Straight Mode в Абу-Даби','Abu Dhabi: Overtake lines and Straight Mode zones')} ↗</a></p>}
        {ref==='B6.3.6' && <p><a href={article+'the-beginners-guide-to-formula-1-tires.61SvF0Kfg29UR2SPhakDqd'} target="_blank" rel="noreferrer">{t('Цвета и составы','Colours and compounds')} · Formula 1 ↗</a></p>}
        <a href={pdf('ABC'.indexOf(ref[0]))+'#page='+page} target="_blank" rel="noreferrer">FIA 2026 · {ref} ↗</a>
        <InsightPanel topic={ref}/>
      </details>)}
    </section>
    <div><Power/><section>
      <h2>{t('Регламент FIA','FIA regulations')} · 2026</h2>
      {docs.map(([title,part,issue,date],i)=><a className="row" key={part} target="_blank" rel="noreferrer" href={pdf(i)}>
        {part[0].toUpperCase()} · {t(title,docNames[i])}<small>№{issue} · {date} ↗</small></a>)}
      <a href="https://www.fia.com/regulation/category/110" target="_blank" rel="noreferrer">{t('Архив редакций FIA','FIA archive')} ↗</a>
    </section></div>
  </div>
}
