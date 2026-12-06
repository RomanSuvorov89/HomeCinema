local source = arg[1]
local tracks, callbacks, pending, commands, timers = {}, {}, {}, {}, {}
local options = {server='http://cinema:9120',query='imdb=tt1234567&type=series&season=1&episode=2',auto=false}
local properties = {sid='no'}
local mp = {
    register_event=function(name, fn) callbacks[name]=fn end,
    add_timeout=function(delay, fn) table.insert(timers, fn) end,
    get_property_native=function() return tracks end,
    get_property=function(name, fallback) return properties[name] or fallback end,
    set_property=function(name, value) properties[name]=value end,
    commandv=function(...) table.insert(commands,{...}) end,
    command_native_async=function(params, fn) table.insert(pending,{params,fn});return #pending end,
    abort_async_command=function() end,
    osd_message=function() end
}
package.preload['mp']=function() return mp end
package.preload['mp.options']=function() return {read_options=function(o)for k,v in pairs(options)do o[k]=v end end} end
package.preload['mp.utils']=function() return {parse_json=function()return {items={{id=string.rep('a',64),label='Russian'}}}end} end
dofile(source)
tracks={{type='sub',lang='rus'}};callbacks['file-loaded']();table.remove(timers,1)();assert(#pending==0,'existing Russian skips search')
tracks={{type='sub',lang='eng'}};callbacks['file-loaded']();table.remove(timers,1)();assert(#pending==1,'missing Russian searches asynchronously')
pending[1][2](true,{status=0,stdout='fixture'});assert(#commands==1);assert(commands[1][1]=='sub-add');assert(commands[1][3]=='auto');assert(properties.sid=='no','offer preserves selection')
callbacks['file-loaded']();table.remove(timers,1)();callbacks['end-file']();pending[2][2](true,{status=0,stdout='fixture'});assert(#commands==1,'stale response cannot affect next file')
tracks={{type='sub',lang='rus',forced=true}};callbacks['file-loaded']();table.remove(timers,1)();assert(#pending==3,'forced Russian is not a full translation')
print('mpv subtitles: native detection, asynchronous search, offer, stale cancellation and forced-only fallback passed')
