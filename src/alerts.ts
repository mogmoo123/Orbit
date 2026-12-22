import {labels, type Job} from './api'

const preference='orbit.notify'
export function notificationState(){
  return 'Notification' in window&&Notification.permission==='granted'&&localStorage.getItem(preference)==='on'
}
export async function toggleNotification(){
  if(!('Notification' in window)) throw new Error('알림 미지원 브라우저 · 홈 화면 앱 또는 Gmail 사용')
  if(notificationState()){localStorage.removeItem(preference);return false}
  const choice=await Notification.requestPermission()
  if(choice!=='granted')throw new Error('브라우저 알림 권한 필요')
  localStorage.setItem(preference,'on')
  return true
}
export async function announce(jobs:Job[]){
  if(!notificationState())return
  const registration='serviceWorker' in navigator?await navigator.serviceWorker.getRegistration().catch(()=>undefined):undefined
  const title='Orbit · ORCA 계산 '+jobs.length+'건 종료'
  const body=jobs.slice(0,5).map(j=>j.name+' · '+labels[j.finalStatus||j.status]).join('\n')
  const tag='orbit-'+jobs[0].id
  try{
    if(registration)await registration.showNotification(title,{body,tag,icon:'/icon-192.png',data:{id:jobs[0].id}})
    else new Notification(title,{body,tag})
  }catch{ /* Most mobile browsers require an installed PWA. */ }
}
