/* HomeCinema automatic Russian subtitle discovery. */
(function () {
    'use strict';
    if (window.HomeCinemaSubtitles) return;
    var mpvLua = /* HOME_CINEMA_SUBTITLE_LUA */ null;
    var current = null, serial = 0, lastMovie = null, nativeTracks = [], publishing = false;
    function enabled() { return Lampa.Storage.field('homecinema_subtitles_search') !== false; }
    function autoUse() { return Lampa.Storage.field('homecinema_subtitles_auto') === true; }
    function api() { return String(window.RomanTracksApi || '').replace(/\/p\/[^/]+$/, ''); }
    function russian(t) {
        var text = [t.lang,t.language,t.label,t.title,t.name,t.tags && t.tags.language,t.tags && t.tags.title].filter(Boolean).join(' ').toLowerCase();
        return /(^|[^a-z])(ru|rus)([^a-z]|$)|russian|русск/.test(text) && !t.forced && !(t.disposition && t.disposition.forced) && !/forced|форс|надпис|signs.only/.test(text);
    }
    function knownTracks(data) {
        var probe=data.ffprobe || {}, streams=probe.streams || (probe.format && probe.format.streams) || [];
        return (Array.isArray(data.subtitles)?data.subtitles:[]).concat(streams.filter(function(t){return t.codec_type==='subtitle';}));
    }
    function context(data) {
        var active=Lampa.Activity.active() || {}, movie=data.movie || data.card || active.movie || active.card || lastMovie || {};
        var filename=String(data.path || data.filename || data.title || '').slice(0,300);
        var part=filename.match(/(?:^|[^a-z0-9])s(\d{1,3})[ ._-]*e(\d{1,3})(?:[^0-9]|$)/i) || filename.match(/(?:^|\D)(\d{1,3})x(\d{1,3})(?:\D|$)/i);
        var season=data.season, episode=data.episode;
        if (part) { season=Number(part[1]);episode=Number(part[2]); }
        var series=movie.media_type==='tv' || movie.first_air_date || movie.number_of_seasons || movie.seasons || season!==undefined;
        var imdb=movie.imdb_id || movie.imdb || (movie.external_ids && movie.external_ids.imdb_id) || data.imdb_id || '';
        var params={type:series?'series':'movie',imdb:imdb,kp_id:movie.kinopoisk_id || '',
            tmdb_id:movie.tmdb_id || ((movie.source || 'tmdb')==='tmdb'?movie.id:'') || '',filename:filename};
        if(series){params.season=season===undefined?'':season;params.episode=episode===undefined?'':episode;}
        return {data:data,params:params,base:api(),native:knownTracks(data),id:++serial};
    }
    function query(params) { return Object.keys(params).map(function(k){return encodeURIComponent(k)+'='+encodeURIComponent(params[k]);}).join('&'); }
    function search(c) {
        if (!c.base || (c.params.type==='series' && (c.params.season==='' || c.params.episode===''))) return Promise.resolve([]);
        return new Promise(function(resolve){
            var xhr=new XMLHttpRequest();xhr.open('GET',c.base+'/subtitles/search.json?'+query(c.params),true);xhr.timeout=24000;
            xhr.onload=function(){
                try { var reply=JSON.parse(xhr.responseText);resolve(xhr.status===200 && Array.isArray(reply.items)?reply.items:[]); }
                catch(_){resolve([]);}
            };
            xhr.onerror=xhr.ontimeout=function(){resolve([]);};xhr.send();
        }).then(function(items){return items.filter(function(item){return /^[a-f0-9]{64}$/.test(item.id || '');}).map(function(item){
            return {url:c.base+'/subtitles/file/'+item.id+'.srt',label:item.label,language:'ru',lang:'rus',homecinema_downloaded:true};
        });});
    }
    function notify(text){if(Lampa.Noty)Lampa.Noty.show(text);}
    function nativeMpv(data) {
        return external(data || {}) && Lampa.Platform.desktop && Lampa.Platform.desktop() && /mpv(?:[. -]?net)?(?:\.exe)?$/i.test(String(Lampa.Storage.field('player_nw_path') || '').replace(/"/g,''));
    }
    function external(data) {
        var mode=data.launch_player || Lampa.Storage.field(data.torrent_hash?'player_torrent':'player');
        return mode && mode!=='inner' && mode!=='lampa';
    }
    function attachBrowser(c,items){
        if(current!==c || !items.length || nativeTracks.some(russian) || !Lampa.Player.opened()) return;
        var video=Lampa.PlayerVideo.video(), previous=video.customSubs || c.data.subtitles || [];
        publishing=true;
        var merged=previous.concat(items).map(function(t){
            var copy={};Object.keys(t).forEach(function(k){if(k!=='mode')copy[k]=t[k];});copy.ready=false;return copy;
        });
        Lampa.Player.subtitles(merged);
        var custom=Lampa.PlayerVideo.video().customSubs || [];
        // Keep real native track objects and their setters; never JSON-clone them.
        Lampa.PlayerVideo.listener.send('subs',{subs:nativeTracks.concat(custom)});
        publishing=false;
        if(autoUse() && custom.length){custom[previous.length].mode='showing';custom[previous.length].selected=true;Lampa.PlayerVideo.subsview(true);}
        notify('Русские субтитры найдены - доступны в меню субтитров');
    }
    function desktopHook(){
        if(!Lampa.Platform.desktop || !Lampa.Platform.desktop() || typeof require!=='function' || !mpvLua) return;
        var cp=require('child_process'),spawn=cp.spawn;
        if(spawn.homecinemaSubtitles) return;
        function wrapped(path,args,options){
            var c=current, configured=String(Lampa.Storage.field('player_nw_path') || '').replace(/"/g,'');
            if(c && c.base && enabled() && String(path)===configured && nativeMpv(c.data) && Array.isArray(args) && args.some(function(x){return x===c.data.url || x===encodeURI(c.data.url);})){
                try {
                    var fs=require('fs'),p=require('path'),dir=p.join(require('os').tmpdir(),'HomeCinema-subtitles');
                    fs.mkdirSync(dir,{recursive:true});var script=p.join(dir,'homecinema_subtitles.lua');fs.writeFileSync(script,mpvLua,'utf8');
                    args=args.slice();args.unshift('--script='+script,'--script-opts=homecinema_subtitles-server='+c.base+',homecinema_subtitles-query='+query(c.params)+',homecinema_subtitles-auto='+(autoUse()?'yes':'no'));
                } catch(e){console.warn('[Subtitles] mpv integration',e);}
            }
            return spawn.call(this,path,args,options);
        }
        wrapped.homecinemaSubtitles=true;cp.spawn=wrapped;
    }
    function start(){
        if(!window.Lampa || !Lampa.Player || !Lampa.PlayerVideo || !Lampa.Storage){setTimeout(start,150);return;}
        desktopHook();
        var play=Lampa.Player.play;
        Lampa.Player.play=function(data){
            var self=this,args=arguments,c=context(data || {});current=c;nativeTracks=[];
            if(!enabled() || !data || data.iptv || c.native.some(russian) || nativeMpv(data)) return play.apply(self,args);
            if(!external(data)) return play.apply(self,args);
            // External apps cannot receive tracks after launch. Prepare their normal subtitle list first.
            notify('Ищем русские субтитры...');
            var waitTimer;
            Promise.race([search(c),new Promise(function(resolve){waitTimer=setTimeout(function(){resolve([]);},10000);})]).then(function(items){
                clearTimeout(waitTimer);
                if(current!==c)return;
                if(items.length){data.subtitles=(data.subtitles || []).concat(items);notify('Русские субтитры добавлены в список плеера');}
                else notify('Русские субтитры не найдены или источник временно недоступен');
                play.apply(self,args);
            });
        };
        Lampa.Listener.follow('full',function(e){if(e.type==='complite' && e.data)lastMovie=e.data.movie;});
        Lampa.PlayerVideo.listener.follow('subs',function(e){if(!publishing)nativeTracks=Array.prototype.slice.call(e.subs || []).filter(function(t){return !t.homecinema_downloaded;});});
        Lampa.Player.listener.follow('ready',function(){
            var c=current;if(!c || c.searched || !enabled())return;
            setTimeout(function(){
                if(current!==c || nativeTracks.some(russian) || c.native.some(russian))return;
                c.searched=true;search(c).then(function(items){attachBrowser(c,items);});
            },1400);
        });
        Lampa.Player.listener.follow('destroy',function(){current=null;nativeTracks=[];});
        if(Lampa.SettingsApi)Lampa.SettingsApi.addParam({component:'player',param:{name:'homecinema_subtitles_search',type:'trigger',default:true},field:{name:'Автопоиск русских субтитров',description:'Скачивать недостающие русские субтитры и добавлять в меню плеера'}});
        if(Lampa.SettingsApi)Lampa.SettingsApi.addParam({component:'player',param:{name:'homecinema_subtitles_auto',type:'trigger',default:false},field:{name:'Включать найденные субтитры',description:'Во встроенном плеере и mpv. Иначе найденный вариант можно выбрать вручную'}});
        window.HomeCinemaSubtitles={context:context,russian:russian,search:search,mpvSource:mpvLua,
            bridgeContext:function(data){var c=current && current.data===data?current:context(data);return enabled()?{server:c.base,query:query(c.params),auto:autoUse()}:null;}};
    }
    start();
})();
