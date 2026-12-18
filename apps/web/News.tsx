import {useEffect, useState} from 'react'
import {api, type Article, type Feed, type Analysis} from '../../packages/api/client'

import {locale,t,ru} from './locale'
const stamp = (date:string) => new Date(date).toLocaleString(locale,{day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'})
const native=(story:Article)=>(story.source==='F1News.ru')===ru

function Translation({story}:{story:Article}){
  const [text,set]=useState('')
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  if(native(story))return null
  return text?<p><small>{t('Перевод','Translation')} · GigaChat</small><br/>{text}</p>:<p>
    <button disabled={busy} onClick={async()=>{
      wait(true);fail('')
      try{set((await api.translate(story.id)).analysis)}
      catch(e){fail((e as Error).message)}finally{wait(false)}
    }}>{busy?'…':t('Перевести · GigaChat','Translate · GigaChat')}</button> {error}</p>
}

function Digest({stories}: {stories:Article[]}) {
  const [result, set] = useState<Analysis>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function run(){
    wait(true); fail('')
    try { set(await api.digest(stories.map(s=>s.id))) }
    catch(e){ fail((e as Error).message) }
    finally {wait(false)}
  }
  return <div className="digest" aria-live="polite">
    {result ? <><small>GigaChat 4 · {t('По заголовкам и анонсам','Based on headlines and excerpts')}</small><p>{result.analysis}</p>
      <details>
        <summary>{t('Проверить по источникам','Check sources')}</summary>
        {stories.map((s,i)=><div className="evidence" key={s.id}>
          <a target="_blank" rel="noreferrer" href={s.url}>[{i+1}] {s.source} · {s.title} ↗</a>
          <p>{s.excerpt || t('У источника нет анонса.','No excerpt available.')}</p>
        </div>)}
      </details>
    </>
      : <button disabled={busy} onClick={run}>{busy?t('Анализируем…','Analysing…'):stories.length===1?t('✦ Краткий разбор','✦ Brief analysis'):t('✦ Сравнить публикации','✦ Compare stories')}</button>}
    {error && <p>{error}</p>}
  </div>
}

export function News(){
  const [feed, set] = useState<Feed>()
  const [search, find] = useState('')
  const [source, filter] = useState('native')
  const [selected, select] = useState<Article[]>([])
  const [size, show] = useState(12)
  const [error, fail] = useState(false)
  const [retry, again] = useState(0)
  useEffect(()=>{
    let active = true
    function load(){
      api.news().then(data=>{if(active){set(data);fail(false)}}).catch(()=>{if(active)fail(true)})
    }
    load()
    const timer = window.setInterval(()=>{if(!document.hidden)load()}, 15*60000)
    return ()=>{active=false;clearInterval(timer)}
  },[retry])
  const visible = feed?.items.filter(i=>(!source || source===i.source || (source==='native' && native(i))) &&
    (!/\b(?:indycar|motogp|f[23])\b|формул[аыеу][- ]?[23]/i.test(i.title) ||
      /\bf1\b|формул[аыеу][- ]?1/i.test(i.title+' '+i.excerpt)) &&
    `${i.title} ${i.excerpt}`.toLowerCase().includes(search.trim().toLowerCase())) ?? []
  function toggle(item:Article){
    select(current=>current.some(s=>s.id===item.id) ? current.filter(s=>s.id!==item.id)
      : current.length<5 ? [...current,item] : current)
  }
  return <>
    <section className="filters">
      <input type="search" aria-label={t('Поиск по ленте','Search news')} placeholder={t('Поиск по заголовкам и анонсам','Search headlines and excerpts')} value={search}
        onChange={e=>{find(e.target.value);show(12)}}/>
      <select aria-label={t('Издание','Publication')} value={source} onChange={e=>{filter(e.target.value);show(12)}}>
        <option value="native">{t('На русском','In English')}</option>
        <option value="">{t('Все издания','All publications')}</option>
        {Object.keys(feed?.updated ?? {}).map(name=><option key={name}>{name}</option>)}
      </select>
      <button onClick={()=>again(retry+1)}>{t('Обновить','Refresh')}</button>
    </section>
    {(!feed && !error) && <p>{t('Собираем ленту…','Loading news…')}</p>}
    {error && <p>{t('Не удалось обновить ленту.','Could not update news.')}</p>}
    {!!feed?.unavailable.length && <p>{t('Могут быть показаны сохранённые записи','Cached articles may be shown')}: {feed.unavailable.join(', ')}</p>}
    {feed && <div className="grid news">
      <div>
        {!visible.length && <section>{t('Нет публикаций по этому запросу.','No matching stories.')}</section>}
        {visible.slice(0,size).map(item=>{
          const chosen = selected.some(s=>s.id===item.id)
          return <section key={item.id}>
            <small>{item.source} · {item.date ? stamp(item.date) : t('Без даты публикации','Undated')}</small>
            <h3><a href={item.url} target="_blank" rel="noreferrer">{item.title} ↗</a></h3>
            {item.excerpt && <p>{item.excerpt}</p>}
            <Translation story={item}/>
            <button className="choose" aria-pressed={chosen} disabled={!chosen && selected.length>=5} onClick={()=>toggle(item)}>
              {chosen?t('✓ Выбрано','✓ Selected'):t('+ Сравнить','+ Compare')}</button>
            <Digest stories={[item]}/>
          </section>
        })}
        {size<visible.length && <button onClick={()=>show(size+12)}>{t('Показать ещё','Show more')} · {visible.length-size}</button>}
      </div>
      <section className="ai basket" id="selection">
        <h2>{t('Разные взгляды','Perspectives')} · {selected.length}/5</h2>
        {selected.length<2 && <p>{t('Выберите от двух до пяти материалов об одном событии. ИИ сравнит анонсы и отделит известные факты от предположений.','Select two to five stories on one topic. AI compares excerpts and separates facts from speculation.')}</p>}
        {selected.map((item,i)=><button className="remove" key={item.id} onClick={()=>toggle(item)}>
          [{i+1}] {item.source} · {item.title} ×</button>)}
        {selected.length>1 && <Digest key={selected.map(s=>s.id).join()} stories={selected}/>}
        {selected.length>0 && <button className="clear" onClick={()=>select([])}>{t('Очистить выбор','Clear selection')}</button>}
        <details><summary>{t('Когда проверены источники','Last source checks')}</summary>
          {Object.entries(feed.updated).map(([name,date])=><p key={name}>{name} · {stamp(date)}</p>)}
        </details>
      </section>
      {selected.length>1 && <a className="jump" href="#selection">{t('К сравнению','Compare')} · {selected.length} ↑</a>}
    </div>}
  </>
}
