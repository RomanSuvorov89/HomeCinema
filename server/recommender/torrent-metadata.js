/* HomeCinema: obtain verified torrent metadata before native magnet discovery. */
(function () {
    'use strict';
    if (window.HomeCinemaTorrentMetadata) return;
    function start() {
        if (!window.Lampa || !Lampa.Torserver || !Lampa.Torserver.hash) {setTimeout(start,150);return;}
        var original=Lampa.Torserver.hash;
        Lampa.Torserver.hash=function(object,success,fail){
            var self=this,args=arguments,link=String(object && object.link || '');
            var match=link.match(/^magnet:\?.*\bxt=urn:btih:([a-f0-9]{40})(?:&|$)/i);
            var base=String(window.RomanTracksApi || '').replace(/\/p\/[^/]+$/,'');
            if(!match || !base)return original.apply(self,args);
            var xhr=new XMLHttpRequest(),done=false;
            function launch(url){
                if(done)return;done=true;
                if(!url)return original.apply(self,args);
                var prepared={};Object.keys(object).forEach(function(k){prepared[k]=object[k];});prepared.link=url;
                // Cache fetch failure must still fall back to the original magnet, once.
                return original.call(self,prepared,success,function(){original.apply(self,args);});
            }
            xhr.open('GET',base+'/torrent-metadata/prepare.json?hash='+match[1].toLowerCase(),true);
            xhr.timeout=6500;
            xhr.onload=function(){
                var response;
                try{response=JSON.parse(xhr.responseText);}catch(_){}
                var expected='/torrent-metadata/file/'+match[1].toLowerCase()+'.torrent';
                launch(xhr.status===200 && response && response.url===expected && response.hash===match[1].toLowerCase()?base+expected:'');
            };
            xhr.onerror=xhr.ontimeout=function(){launch('');};
            xhr.send();
        };
        window.HomeCinemaTorrentMetadata={installed:true};
    }
    start();
})();
