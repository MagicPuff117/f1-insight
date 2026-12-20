import {useEffect,useState,useMemo} from 'react'
import type {Race, Trace} from '../../packages/api/client'
import {t,track} from './locale'
import {StartFinish} from './StartFinish'

type Shape={year:number;source:string;points:[number,number][]}
const cache=new Map<string,Shape>()
export function Circuit({race,traces,colors,m,move}:{race:Race;traces?:Trace[];colors?:string[];m?:number;move?:(m:number)=>void}){
  const [shape,set]=useState<Shape|undefined>(cache.get(race.circuit))
  const [failed,fail]=useState(false)
  useEffect(()=>{
    let active=true
    const id=race.circuit
    if(!cache.has(id)) fetch(`/${id}.json`).then(r=>r.json()).then(data=>{
      cache.set(id,data);if(active)set(data)
    }).catch(()=>{if(active)fail(true)})
    else set(cache.get(id))
    return ()=>{active=false}
  },[race.circuit])
  const points=shape?.points??[]
  const length=race.length??1
  const at=(i:number)=>length*i/(points.length-1)
  const marker=points[Math.round((m??0)/length*(points.length-1))]
  const segments=useMemo(()=>traces && colors && points.slice(1).map((p,i)=>{
    const distance=at(i+.5)
    const [a,b]=traces.map(tr=>tr.samples.reduce((a,b)=>Math.abs(a[0]-distance)<Math.abs(b[0]-distance)?a:b))
    const diff=a[1]-b[1]
    return <line key={i} x1={points[i][0]} y1={points[i][1]} x2={p[0]} y2={p[1]}
      stroke={Math.abs(diff)<2?'#8991a1':colors[diff>0?0:1]} strokeWidth={8} strokeLinecap="round"/>
  }),[points,traces,colors,length])
  if(!shape)return <small>{failed?t('Нет схемы','Layout unavailable'):'…'}</small>
  return <svg className={move?'circuit interactive':'circuit'} viewBox="0 0 600 330" role="img"
    aria-label={track(race)} onClick={e=>{
      if(!move)return
      const svg=e.currentTarget
      const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM()!.inverse())
      const distances=points.map(([x,y])=>Math.hypot(pt.x-x,pt.y-y))
      move(Math.round(at(distances.indexOf(Math.min(...distances)))))
    }}>
    <title>{track(race)} · {shape.source} {shape.year}</title>
    <polyline className="outline" points={points.join(' ')} pathLength="1" strokeLinejoin="round" fill="none" stroke="#e0e5ef" strokeWidth="9"/>
    {segments}
    <StartFinish points={points}/>
    {move!==undefined && <circle cx={marker[0]} cy={marker[1]} r="13" fill="#ff413c" stroke="white" strokeWidth="4"/>}
  </svg>
}