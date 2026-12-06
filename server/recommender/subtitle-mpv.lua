-- HomeCinema: inspect actual tracks, then discover Russian subtitles in background.
local mp = require 'mp'
local utils = require 'mp.utils'
local options = {server='', query='', auto=false}
require('mp.options').read_options(options, 'homecinema_subtitles')
local generation = 0
local request = nil

local function has_russian()
    for _, t in ipairs(mp.get_property_native('track-list', {})) do
        local lang = string.lower(t.lang or '')
        local title = string.lower(t.title or '')
        local ru = lang == 'ru' or lang == 'rus' or lang:match('^ru[-_]') or title:find('russian') or title:find('Рус') or title:find('рус')
        local forced = t.forced or title:find('forced') or title:find('форс') or title:find('надпис')
        if t.type == 'sub' and ru and not forced then return true end
    end
    return false
end

local function cancel()
    generation = generation + 1
    if request then mp.abort_async_command(request); request = nil end
end

mp.register_event('end-file', cancel)
mp.register_event('file-loaded', function()
    cancel()
    local token = generation
    mp.add_timeout(0.8, function()
        if token ~= generation or has_russian() or options.server == '' or options.query == '' then return end
        local url = options.server .. '/subtitles/search.json?' .. options.query
        request = mp.command_native_async({name='subprocess', playback_only=true,
            args={'curl','--noproxy','*','--fail','--silent','--max-time','25','--max-filesize','65536',url},
            capture_stdout=true, capture_stderr=true}, function(success, result)
            request = nil
            if token ~= generation or has_russian() then return end
            if not success or not result or result.status ~= 0 then
                mp.osd_message('Поиск русских субтитров временно недоступен', 4)
                return
            end
            local data = utils.parse_json(result.stdout or '')
            if not data or not data.items or #data.items == 0 then
                mp.osd_message('Русские субтитры для этой серии не найдены', 4)
                return
            end
            local previous_sid = mp.get_property('sid', 'no')
            for index, item in ipairs(data.items) do
                if index > 3 then break end
                -- Only cached files issued by our server, never arbitrary command input.
                if item.id and #item.id == 64 and item.id:match('^[a-f0-9]+$') then
                    local path = options.server .. '/subtitles/file/' .. item.id .. '.srt'
                    mp.commandv('sub-add', path, options.auto and index == 1 and 'select' or 'auto', item.label or 'Русские - OpenSubtitles', 'rus')
                end
            end
            if not options.auto then mp.set_property('sid', previous_sid) end
            mp.osd_message('Русские субтитры найдены. Выберите их в меню субтитров', 7)
        end)
    end)
end)
