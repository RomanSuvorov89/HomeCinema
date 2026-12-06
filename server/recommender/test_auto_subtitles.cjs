const fs=require('fs'),vm=require('vm'),assert=require('assert');
const code=fs.readFileSync('auto-subtitles.js','utf8');
const ticket='a'.repeat(64);
function fixture(mode='inner',platform='browser'){
 let events={},videoEvents={},timers=[],calls=[],requests=[],notices=[],params=[],spawns=[];
 let video={customSubs:[]},settings={player:mode,player_torrent:mode,player_nw_path:'C:/mpvnet.exe'};
 let cp={spawn(...args){spawns.push(args);return 'process';}};
 const ctx={console,Promise,encodeURIComponent,encodeURI,JSON,Number,String,Array,Object,Date,
  setTimeout(f,ms){timers.push({f,ms});return timers.length;},clearTimeout(){},window:null,
  XMLHttpRequest:function(){this.open=(method,url)=>{this.url=url};this.send=()=>requests.push(this);},
  Lampa:{Storage:{field:k=>settings[k]},Activity:{active:()=>({movie:{id:42,source:'tmdb',media_type:'tv',imdb_id:'tt1234567'}})},
   Platform:{desktop:()=>platform==='desktop'},Listener:{follow(){}},Noty:{show:t=>notices.push(t)},SettingsApi:{addParam:p=>params.push(p)},
   Player:{play(data){calls.push(data);if(platform==='desktop')cp.spawn(settings.player_nw_path,[data.url]);},opened:()=>true,
    subtitles(list){video.customSubs=list.map(t=>({...t}));videoEvents.subs({subs:video.customSubs});},
    listener:{follow:(name,f)=>events[name]=f}},PlayerVideo:{subsview(){},video:()=>video,listener:{follow:(name,f)=>videoEvents[name]=f,send:(name,e)=>videoEvents[name](e)}}},
  require(name){return name==='child_process'?cp:name==='fs'?{mkdirSync(){},writeFileSync(){}}:name==='path'?{join:(...xs)=>xs.join('/')}:name==='os'?{tmpdir:()=>'/tmp'}:null;}};
 ctx.window=ctx;ctx.RomanTracksApi='http://cinema:9120/p/wife';vm.createContext(ctx);
 vm.runInContext(code.replace('/* HOME_CINEMA_SUBTITLE_LUA */ null',JSON.stringify('fixture lua')),ctx);
 return {ctx,events,videoEvents,timers,calls,requests,notices,settings,video,spawns,
  answer(items=[{id:ticket,label:'Русские - релиз'}]){let x=requests.at(-1);x.status=200;x.responseText=JSON.stringify({items});x.onload();}};
}
async function flush(){for(let i=0;i<8;i++)await Promise.resolve();}
(async()=>{
 let f=fixture();let data={url:'http://server/video',path:'Show.S02E03.mkv'};
 f.ctx.Lampa.Player.play(data);assert.equal(f.calls.length,1,'internal playback starts without waiting for network');
 f.events.ready();f.timers.find(t=>t.ms===1400).f();assert.equal(f.requests.length,1);
 assert(f.requests[0].url.includes('season=2&episode=3'));assert(!f.requests[0].url.includes('/p/wife/'));
 f.answer();await flush();assert.equal(f.video.customSubs.length,1);assert.equal(f.video.customSubs[0].homecinema_downloaded,true);
 assert.notEqual(f.video.customSubs[0].selected,true,'offer instead of forcing new selection');
 assert(f.notices.some(t=>t.includes('найдены')));
 f=fixture();f.ctx.Lampa.Player.play(data);f.videoEvents.subs({subs:[{language:'ru',label:'Русские полные'}]});f.events.ready();f.timers.find(t=>t.ms===1400).f();
 assert.equal(f.requests.length,0,'existing Russian subtitle suppresses search');
 f=fixture();f.ctx.Lampa.Player.play({...data,ffprobe:{streams:[{codec_type:'subtitle',tags:{language:'rus'}}]}});f.events.ready();f.timers.find(t=>t.ms===1400).f();assert.equal(f.requests.length,0);
 f=fixture();f.ctx.Lampa.Player.play(data);f.events.ready();f.timers.find(t=>t.ms===1400).f();f.events.destroy();f.answer();await flush();assert.equal(f.video.customSubs.length,0,'stale response cannot attach to closed playback');
 f=fixture('android');f.ctx.Lampa.Player.play({...data});assert.equal(f.calls.length,0);f.answer();await flush();assert.equal(f.calls.length,1);assert.equal(f.calls[0].subtitles[0].language,'ru');
 f=fixture('android');f.ctx.Lampa.Player.play(data);f.timers.find(t=>t.ms===10000).f();await flush();assert.equal(f.calls.length,1,'external timeout fails open');f.answer();await flush();assert.equal(f.calls.length,1);
 f=fixture('other','desktop');f.ctx.Lampa.Player.play(data);assert.equal(f.calls.length,1,'mpv playback does not wait for provider');assert.equal(f.requests.length,0);assert(f.spawns[0][1].some(a=>a.startsWith('--script=')));assert(f.spawns[0][1].some(a=>a.includes('season=2&episode=3')));
 f=fixture();f.settings.homecinema_subtitles_search=false;f.ctx.Lampa.Player.play(data);f.events.ready();assert.equal(f.requests.length,0);
 f=fixture();assert(f.ctx.HomeCinemaSubtitles.russian({language:'ru-RU'}));assert(!f.ctx.HomeCinemaSubtitles.russian({language:'rus',label:'Forced'}));
 console.log('Auto subtitles: internal/no-RU detection, exact episode, offer, stale cancellation, Android handoff, bounded wait, mpv background, opt-out passed');
})().catch(e=>{console.error(e);process.exit(1);});
