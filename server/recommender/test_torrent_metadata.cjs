const fs=require('fs'),vm=require('vm'),assert=require('assert');
const code=fs.readFileSync('torrent-metadata.js','utf8'),hash='a'.repeat(40);
function fixture(){let calls=[],req=[];let original=function(...a){calls.push(a)};let c={window:null,Lampa:{Torserver:{hash:original}},RomanTracksApi:'http://server:9120/p/wife',setTimeout(){},XMLHttpRequest:function(){this.open=(m,u)=>this.url=u;this.send=()=>req.push(this)}};c.window=c;vm.createContext(c);vm.runInContext(code,c);return{c,calls,req};}
let f=fixture(),obj={link:'magnet:?xt=urn:btih:'+hash+'&tr=http://tracker',title:'series',data:{movie:42}},ok=()=>{},bad=()=>{};
f.c.Lampa.Torserver.hash(obj,ok,bad);assert.equal(f.calls.length,0);let q=f.req[0];q.status=200;q.responseText=JSON.stringify({hash,url:'/torrent-metadata/file/'+hash+'.torrent'});q.onload();assert.equal(f.calls.length,1);assert(f.calls[0][0].link.startsWith('http://server:9120/torrent-metadata/'));assert.equal(obj.link.startsWith('magnet:'),true);assert.equal(f.calls[0][0].data,obj.data);assert.equal(f.calls[0][1],ok);f.calls[0][2]();assert.equal(f.calls[1][0],obj,'TorrServer download failure uses original magnet');
f=fixture();f.c.Lampa.Torserver.hash(obj,ok,bad);f.req[0].ontimeout();f.req[0].onerror();assert.equal(f.calls.length,1);assert.equal(f.calls[0][0],obj);
f=fixture();f.c.Lampa.Torserver.hash({link:'http://tracker/file.torrent'},ok,bad);assert.equal(f.req.length,0);assert.equal(f.calls.length,1);
f=fixture();f.c.Lampa.Torserver.hash(obj,ok,bad);q=f.req[0];q.status=200;q.responseText=JSON.stringify({hash,url:'http://evil/file'});q.onload();assert.equal(f.calls[0][0],obj);
console.log('Magnet metadata: verified URL handoff, preserved context, native fallback, single timeout completion, direct torrent unchanged passed');
