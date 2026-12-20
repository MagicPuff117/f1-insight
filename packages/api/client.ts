export type Driver = {
  id: string; name: string; code: string; team: string; teamId: string
  points: number; position: number; wins: number; podiums: number; history: number[]
}
export type Team = {
  scores:Record<string,number>
  position: number; name: string; points: number; wins: number; drivers: string[]
  leadership: {principal:string; other:string; note:string; otherEn:string;noteEn:string;source:string} | null
}
export type Race = {
  circuit:string;lat:number;lon:number;city:string;length:number|null;start:string;laps:number|null;participants:string[]
  round: number; name: string; date: string; track: string; sprint: boolean; speeds:Record<string,number>
}
export type Lap = {n:number;seconds:number;sectors:(number|null)[];trap:number|null;out:boolean;start:string|null}
export type Pace = {length:number;laps:Lap[];stints:{first:number;last:number;tyre:string|null;age:number|null}[];
  pits:{n:number;stop:number|null;lane:number|null}[]}
export type Trace = {samples:[number,number,number|null,number|null,number|null,number|null,number?][];
  corners:{name:string;fraction:number}[]}
export type Session = {
  start: string; code: 'FP1'|'FP2'|'FP3'|'SQ'|'S'|'Q'|'R'
  weather: {air:number|null; track:number|null; humidity:number|null; wind:number|null; rain:boolean|null; samples:number} | null
  rows: {position: string|number|null; driver: string; driverId?:string; team: string|null; points?:number; time?:string;
         laps?:number|string; times?:(string|null)[]; status?:string; best?:string; lap?:string; fastest?:boolean; grid?:string}[]
}
export type Article = {id:string; source:string; title:string; url:string; excerpt:string; date:string|null}
export type Feed = {items:Article[]; unavailable:string[]; updated:Record<string,string>}
export type Season = {
  year: number; updated: string; source: string; drivers: Driver[]; rounds: string[]
  calendar: Race[]; teams: Team[]
}
export type Pair = {season: number; left: string; right: string}
export type Analysis = {analysis: string; model: string; source?: string}
export type LapPair = Pair & {round:number;leftLap:number;rightLap:number;sensors:boolean;focus:'strategy'|'telemetry'}
export type Source={ref:string;page:number;issue:string;date:string;body:string;url:string}
export type Insight = Analysis & {refs:string[];sources?:Source[];commentary?:string;pairedPace?:{
  numbers:number[];faster:string|null;medianGap:number;winsByDriver:number[]
}|null;evidence?:{
  name:string;lap:number;compound:string|null;estimatedAgeBeforeLap:number|null
  sensors?:{peakKmh:number;minimumKmh:number;fullThrottleSamplePct?:number;brakeSamplePct?:number}
}[]}

const base = import.meta.env.VITE_API_URL || ''
const saved = document.cookie.match(/(?:^|;\s*)f1lang=(ru|en)(?:;|$)/)?.[1] || localStorage.getItem('f1lang')
export const lang = saved==='ru'||saved==='en'?saved:navigator.language.toLowerCase().startsWith('ru')?'ru':'en'
document.documentElement.lang=lang
export type AppView='calendar'|'drivers'|'teams'|'news'|'weekend'|'results'|'telemetry'|'strategy'|'rules'
export type ChatContext={season:number;view?:AppView;round?:number;drivers:string[];laps:number[]}
export type ToolNavigation={
  view:AppView;season:number;round?:number;session?:Session['code'];position?:number;
  drivers?:string[];laps?:number[];query?:string;ref?:string
}
export type Saved=ChatContext & {id:string}
export type Proposal={token:string;before:ChatContext|null;after:ChatContext}
export type ChatRequest=ChatContext & {public:true;question:string;previous?:string;target?:string}
export type Credentials={login:string;password:string;confirmation?:string;remember:boolean}
export type ChatReply={status:'ok'|'clarify'|'error';answer:string;traceId:string;steps:{
  tool:'find_final_race'|'filter_results'|'compare_drivers'|'compare_laps'|'search_rules'|'save_comparison'|'update_comparison';evidence?:string;error?:boolean;sources?:Source[];proposal?:Proposal;navigation?:ToolNavigation
}[]}
async function request<T>(path: string, body?: object): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(()=>controller.abort(), path==='chat'?125000:body ? 40000 : path.includes('/pace/') ? 32000 : 15000)
  try {
    const response = await fetch(`${base}/api/${path}`, {
      signal: controller.signal,credentials:'include', ...(body && {
        method: 'POST', headers: {'Content-Type': 'application/json','X-F1-Client':'1'}, body: JSON.stringify({...body,lang})
      })
    })
    const json = await response.json()
    if (!response.ok) {
      if(response.status===401&&!path.startsWith('auth/'))window.dispatchEvent(new Event('session-expired'))
      if(lang==='en'&&response.status===401)throw Error('Incorrect username or password.')
      if(lang==='en'&&response.status===409&&path==='auth/register')throw Error('Username already taken.')
      if(lang==='en'&&response.status===409&&path==='comparisons/decide')throw Error('Expired or already processed. Refresh your list.')
      if(lang==='en')throw Error(({429:'Request limit reached. Try later.',404:'No data available for this selection.',409:'Analysis is in progress.',503:'Service unavailable. Try later.',502:'GigaChat did not respond.'} as Record<number,string>)[response.status]??'Unable to process the request.')
      throw Error(typeof json.detail === 'string' ? json.detail : 'Ошибка API')
    }
    return json
  } finally {clearTimeout(timeout)}
}
export const api = {
  me:()=>request<{login:string|null}>('auth/me'),
  signIn:(body:Credentials)=>request<{login:string}>(body.confirmation===undefined?'auth/login':'auth/register',body),
  logout:()=>request('auth/logout',{}),
  saved:()=>request<Saved[]>('comparisons'),
  propose:(body:ChatContext & {target?:string})=>request<Proposal>('comparisons/propose',body),
  decide:(token:string,confirm:boolean)=>request<{saved:boolean}>('comparisons/decide',{token,confirm}),
  chat: (body:ChatRequest) => request<ChatReply>('chat',body),
  health: () => request<{seasons: number[]; ai: boolean}>('health'),
  season: (year: number) => request<Season>(`seasons/${year}`),
  weekend: (year:number, round:number) => request<{sessions:Session[]}>(`seasons/${year}/races/${round}`),
  pace: (year:number, round:number, driver:string) => request<Pace>(`seasons/${year}/races/${round}/pace/${driver}`),
  trace: (year:number, round:number, driver:string, lap:number) => request<Trace>(`seasons/${year}/races/${round}/trace/${driver}/${lap}`),
  news: () => request<Feed>('news'),
  digest: (ids:string[]) => request<Analysis>('news/analysis',{ids}),
  translate: (id:string) => request<Analysis>('news/analysis',{ids:[id],translate:true}),
  explain: (ref:string) => request<Insight>('rules/analysis',{ref}),
  rules: (query:string) => request<{sources:Source[]}>('rules/search',{query}),
  analyzeLaps: (plan:LapPair) => request<Insight>('telemetry/analysis',plan),
  ghost: (plan:LapPair) => request<{sector:{sector:number;gap:number;gains:number[]};commentary:string;model:string;summary?:string;source?:'ai'|'timing'}>('ghost/analysis',plan),
  compare: (pair: Pair) => request<Analysis>('compare', pair)
}
