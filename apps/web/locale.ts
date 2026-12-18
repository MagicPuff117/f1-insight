import {lang,type Race} from '../../packages/api/client'
export const ru=lang==='ru'
export const t=(r:string,e:string)=>ru?r:e
export const locale=t('ru-RU','en-GB')
export const pad=(n:number)=>String(n).padStart(2,'0')
export function toggleLanguage(){
  const next=ru?'en':'ru'
  document.cookie=`f1lang=${next}; Path=/; Max-Age=31536000; SameSite=Lax`
  localStorage.setItem('f1lang',next)
  location.reload()
}
const circuits:Record<string,string[]>={
  albert_park:['Австралии','Мельбурн','Альберт-Парк','AUS'],
  shanghai:['Китая','Шанхай','Шанхайский автодром','CHN'],
  suzuka:['Японии','Судзука','Судзука','JPN'],
  bahrain:['Бахрейна','Сахир','Бахрейн','BHR'],
  jeddah:['Саудовской Аравии','Джидда','Джидда Корниш','KSA'],
  miami:['Майами','Майами','Международный автодром Майами','MIA'],
  imola:['Эмилии-Романьи','Имола','Имола','EMI'],
  monaco:['Монако','Монте-Карло','Монте-Карло','MON'],
  catalunya:['Барселоны','Барселона','Барселона-Каталунья','CAT'],
  villeneuve:['Канады','Монреаль','Автодром имени Жиля Вильнёва','CAN'],
  red_bull_ring:['Австрии','Шпильберг','Ред Булл Ринг','AUT'],
  silverstone:['Великобритании','Сильверстоун','Сильверстоун','GBR'],
  spa:['Бельгии','Спа','Спа-Франкоршам','BEL'],
  hungaroring:['Венгрии','Будапешт','Хунгароринг','HUN'],
  zandvoort:['Нидерландов','Зандворт','Зандворт','NED'],
  monza:['Италии','Монца','Монца','ITA'],
  madring:['Испании','Мадрид','Мадринг','ESP'],
  baku:['Азербайджана','Баку','Городская трасса Баку','AZE'],
  sepang:['Бахрейна в Малайзии','Куала-Лумпур','Сепанг','MAS'],
  marina_bay:['Сингапура','Сингапур','Марина-Бэй','SGP'],
  americas:['США','Остин','Трасса Америк','USA'],
  rodriguez:['Мехико','Мехико','Автодром имени братьев Родригес','MEX'],
  interlagos:['Сан-Паулу','Сан-Паулу','Интерлагос','BRA'],
  vegas:['Лас-Вегаса','Лас-Вегас','Лас-Вегас Стрип','LAS'],
  losail:['Катара','Лусаил','Лусаил','QAT'],
  yas_marina:['Абу-Даби','Абу-Даби','Яс-Марина','UAE']
}
export const gp=(r:Race)=>ru && circuits[r.circuit]?'Гран-при '+(r.name==='Spanish Grand Prix'?'Испании':circuits[r.circuit][0]):r.name
export const track=(r:Race)=>ru?circuits[r.circuit]?.[2]??r.track:r.track
export const city=(r:Race)=>ru?circuits[r.circuit]?.[1]??r.city:r.city
export const code=(r:Race)=>circuits[r.circuit]?.[3]??r.circuit
const names:Record<string,string>={
  ARON:'Арон',Aron:'Арон',Beganovic:'Беганович',Browning:'Браунинг',Crawford:'Кроуфорд',Câmara:'Камара',
  Drugovich:'Другович',Dunne:'Данн',Fornaroli:'Форнароли',Fuoco:'Фуоко',Herta:'Херта',Hulkenberg:'Хюлькенберг',
  IWASA:'Иваса',Iwasa:'Иваса',Martins:'Мартен',Mini:'Мини',"O'Ward":'О’Уорд',Perez:'Перес',Shields:'Шилдс',
  Slater:'Слейтер',Tsolov:'Цолов',Vandoorne:'Вандорн',Vesti:'Вести',
  'Andrea Kimi Antonelli':'Андреа Кими Антонелли','Max Verstappen':'Макс Ферстаппен','George Russell':'Джордж Расселл',
  'Lando Norris':'Ландо Норрис','Lewis Hamilton':'Льюис Хэмилтон','Charles Leclerc':'Шарль Леклер',
  'Oscar Piastri':'Оскар Пиастри','Isack Hadjar':'Изак Аджар','Liam Lawson':'Лиам Лоусон',
  'Pierre Gasly':'Пьер Гасли','Arvid Lindblad':'Арвид Линдблад','Franco Colapinto':'Франко Колапинто',
  'Oliver Bearman':'Оливер Берман','Gabriel Bortoleto':'Габриэл Бортолето','Nico Hülkenberg':'Нико Хюлькенберг',
  'Carlos Sainz':'Карлос Сайнс','Esteban Ocon':'Эстебан Окон','Fernando Alonso':'Фернандо Алонсо',
  'Alexander Albon':'Александр Албон','Yuki Tsunoda':'Юки Цунода','Ryo Hirakawa':'Рё Хиракава',
  'Lance Stroll':'Лэнс Стролл','Valtteri Bottas':'Валттери Боттас','Sergio Pérez':'Серхио Перес',
  'Rafael Camara':'Рафаэл Камара','Jack Doohan':'Джек Дуэн'
}
for(const [en,local] of Object.entries(names))names[en.split(' ').pop()!]=local.split(' ').pop()!
export const person=(name:string)=>ru?names[name]??name:name
const compounds:Record<string,string>={SOFT:'Мягкие',MEDIUM:'Средние',HARD:'Жёсткие',INTERMEDIATE:'Промежуточные',WET:'Дождевые',UNKNOWN:'Нет данных'}
export const compound=(name:string|null|undefined)=>name?(ru?compounds[name]??name:name):'—'
export const fmt=(iso:string,opts:Intl.DateTimeFormatOptions={day:'numeric',month:'long'})=>
  new Date(iso).toLocaleDateString(locale,{...opts,timeZone:'UTC'})
