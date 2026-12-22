import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'

const source=readFileSync(new URL('../public/sw.js',import.meta.url),'utf-8')
function harness(url) {
  const listeners={},cached=[],removed=[],calls=[]
  let claimed=false,activated=false
  const cache={
    async match(){return null},
    async addAll(urls){cached.push(...urls.map(item=>item.url))},
    async keys(){return []},
    async put(url){cached.push(url)}
  }
  const self={
    location:new URL(url),
    addEventListener:(key,fn)=>{listeners[key]=fn},
    skipWaiting:async()=>{activated=true},
    clients:{claim:async()=>{claimed=true}}
  }
  const fetch=async target=>{
    calls.push(target)
    return new Response('<div id="root"></div><script src="/assets/index-123456.js"></script><a href="/api/state">API</a>',
      {headers:{"Content-Type":"text/html"}})
  }
  class LocalRequest extends Request{
    constructor(path,options){super(new URL(path,url),options)}
  }
  vm.runInNewContext(source,{self,fetch,URL,Response,Request:LocalRequest,caches:{
    async keys(){return ['not-orbit','orbit-public-shell-v1']},
    async delete(name){removed.push(name)},
    async open(){return cache}
  }})
  async function fire(event,properties={}){
    let answer
    const tasks=[]
    listeners[event]({...properties,respondWith:r=>{answer=r},waitUntil:t=>tasks.push(t)})
    await Promise.all(tasks)
    return answer
  }
  return {fire,cached,removed,calls,ready:()=>claimed&&activated, Request:LocalRequest}
}

test('loopback upgrades never intercept a deployed build or retain obsolete shell files',async()=>{
  const h=harness('http://127.0.0.1:7842/')
  await h.fire('install')
  await h.fire('activate')
  assert.ok(h.ready())
  assert.deepEqual(h.removed,['orbit-public-shell-v1'])
  await h.fire('fetch',{request:new h.Request('/assets/index-123456.js')})
  assert.deepEqual(h.cached,[])
  assert.deepEqual(h.calls,[])
})
test('remote shell cache contains public assets only, without credentials and API responses',async()=>{
  const h=harness('https://orbit.example/')
  await h.fire('install')
  await h.fire('activate')
  assert.ok(h.ready())
  assert.equal(h.cached.at(-1),'/')
  assert.ok(h.cached.includes('https://orbit.example/assets/index-123456.js'))
  assert.ok(!h.cached.some(x=>x.includes('/api/')))
  for (const [path,headers] of [
    ['/api/state',{}],['/assets/index-123456.js?old',{}],
    ['/icon-192.png',{Authorization:'Bearer example'}],['/orbit.svg',{'X-Orbit':'1'}]
  ])assert.equal(await h.fire('fetch',{request:new h.Request(path,{headers})}),undefined)
  assert.deepEqual(h.calls,['/'])
})
