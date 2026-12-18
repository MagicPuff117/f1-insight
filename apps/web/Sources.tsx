import type {Source} from '../../packages/api/client'
import {t} from './locale'

export function Sources({items}:{items:Source[]}){
  return <div className="fiaSources">{items.map((s,i)=><div key={`${s.ref}-${s.page}-${i}`}>
    <a target="_blank" rel="noreferrer" href={s.url}>FIA · {s.ref} · {t('стр.','p.')} {s.page} ↗</a>
    <details>
      <summary>{t('Оригинал','Original')} · №{s.issue} · {s.date}</summary>
      <p lang="en">{s.body}</p>
    </details>
  </div>)}</div>
}
