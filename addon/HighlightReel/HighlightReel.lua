-- HighlightReel: shows your killing blows and deaths as a small colour strip in a screen
-- corner. The highlightreel app (Python, outside the game) reads those pixels from the screen
-- and clips kill streaks with OBS. Display only: no input, no files written.
--
-- Strip, left to right, one cell each:
--   [magenta] [cyan]  marker, lets the reader find the strip
--   [sequence]        colour for a counter 0-7, bumped on every event (two kills = two changes)
--   [event]           blue = idle, green = kill, red = death, yellow = test kill,
--                     white = duel started, cyan = duel won, magenta = duel lost

local ADDON = "HighlightReel"
local TAG = "|c66CC66[HighlightReel]|r "

-- The 8 corners of the RGB cube, far apart so screen gamma/HDR can't blur them together.
-- The reader uses the same table (highlightreel/strip.py); keep them in step.
local SEQ_COLORS = {
    [0] = {0, 0, 0}, {1, 0, 0}, {0, 1, 0}, {0, 0, 1},
    {1, 1, 0}, {0, 1, 1}, {1, 0, 1}, {1, 1, 1},
}
local EVENT_COLORS = {
    idle = {0, 0, 1},
    kill = {0, 1, 0},
    death = {1, 0, 0},
    test = {1, 1, 0},
    duel_start = {1, 1, 1},
    duel_won = {0, 1, 1},
    duel_lost = {1, 0, 1},
}
local MARKER = { {1, 0, 1}, {0, 1, 1} }

local HOLD_MS = 250        -- each event stays on screen at least this long (reader polls ~30 Hz)
local DEDUPE_MS = 1000     -- same target killed twice within this window = one kill
local SHOW_AFTER_TEST_MS = 60000
local SHOW_AFTER_DUEL_MS = 5000   -- keep the strip up long enough for the result to be read

local defaults = {
    debug = false,
    where = "bg",     -- bg | pvp | all
    always = false,   -- show the strip everywhere, not only where kills count
    size = 8,
    x = 0,
    y = 0,
}

local sv
local win
local cells = {}
local seq = 0
local current = "idle"
local queue = {}
local lastShownAt = 0
local recentTargets = {}
local showUntil = 0
local testRunning = false
local duelActive = false

local function Print(msg) d(TAG .. msg) end
local function Debug(msg) if sv and sv.debug then Print("|c999999" .. msg .. "|r") end end
local function Now() return GetGameTimeMilliseconds() end

local function InScope()
    if sv.where == "all" then return true end
    local bg = IsActiveWorldBattleground and IsActiveWorldBattleground() or false
    if sv.where == "pvp" then
        return bg or (IsPlayerInAvAWorld and IsPlayerInAvAWorld()) or false
    end
    return bg
end

local function SetCell(i, rgb)
    cells[i]:SetColor(rgb[1], rgb[2], rgb[3], 1)
end

local function Paint()
    SetCell(1, MARKER[1])
    SetCell(2, MARKER[2])
    SetCell(3, SEQ_COLORS[seq])
    SetCell(4, EVENT_COLORS[current])
end

local function UpdateVisibility()
    if not win then return end
    local visible = sv.always or InScope() or duelActive or Now() < showUntil
    win:SetHidden(not visible)
end

local function Layout()
    local s = sv.size
    win:ClearAnchors()
    win:SetAnchor(TOPLEFT, GuiRoot, TOPLEFT, sv.x, sv.y)
    win:SetDimensions(s * 4, s)
    for i = 1, 4 do
        cells[i]:ClearAnchors()
        cells[i]:SetAnchor(TOPLEFT, win, TOPLEFT, (i - 1) * s, 0)
        cells[i]:SetDimensions(s, s)
    end
end

local function BuildUI()
    win = WINDOW_MANAGER:CreateTopLevelWindow(ADDON .. "Strip")
    win:SetDrawLayer(DL_OVERLAY)
    win:SetDrawTier(DT_HIGH)
    win:SetMouseEnabled(false)
    win:SetClampedToScreen(true)
    for i = 1, 4 do
        local tex = WINDOW_MANAGER:CreateControl(ADDON .. "Cell" .. i, win, CT_TEXTURE)
        tex:SetDrawLayer(DL_OVERLAY)
        tex:SetDrawTier(DT_HIGH)
        cells[i] = tex
    end
    Layout()
    Paint()
    UpdateVisibility()
end

-- Show queued events one at a time, each for at least HOLD_MS.
local function Pump()
    if #queue == 0 then
        EVENT_MANAGER:UnregisterForUpdate(ADDON .. "Pump")
        return
    end
    if Now() - lastShownAt < HOLD_MS then return end
    current = table.remove(queue, 1)
    seq = (seq + 1) % 8
    lastShownAt = Now()
    Paint()
    UpdateVisibility()
    Debug(string.format("strip: seq=%d event=%s", seq, current))
end

local function Emit(kind)
    table.insert(queue, kind)
    EVENT_MANAGER:RegisterForUpdate(ADDON .. "Pump", 20, Pump)
    Pump()
end

local function OnKillingBlow(_, result, isError, abilityName, _, _, sourceName, sourceType,
                             targetName, targetType, hitValue, _, _, _, sourceUnitId, targetUnitId, abilityId)
    local mine = sourceType == COMBAT_UNIT_TYPE_PLAYER or sourceType == COMBAT_UNIT_TYPE_PLAYER_PET
    local target = zo_strformat("<<1>>", targetName or "")
    local inScope = InScope()
    local now = Now()
    local dupe = false
    if targetUnitId and targetUnitId ~= 0 then
        local last = recentTargets[targetUnitId]
        dupe = last ~= nil and now - last < DEDUPE_MS
        recentTargets[targetUnitId] = now
    end
    Debug(string.format("killing blow: target=%s mine=%s source=%s targetType=%s ability=%s (%s) inScope=%s dupe=%s",
        target, tostring(mine), tostring(sourceType), tostring(targetType),
        zo_strformat("<<1>>", abilityName or ""), tostring(abilityId), tostring(inScope), tostring(dupe)))
    if mine and inScope and not dupe then
        Emit("kill")
    end
end

local function OnPlayerDead()
    local inScope = InScope()
    Debug("you died, inScope=" .. tostring(inScope))
    if inScope then Emit("death") end
end

-- Debug only: battlegrounds also announce kills with their own event. Printed so we can
-- compare it against the combat event in a real match.
local function OnBattlegroundKill(_, ...)
    if not (sv and sv.debug) then return end
    local parts = {}
    for i = 1, select("#", ...) do parts[#parts + 1] = tostring((select(i, ...))) end
    Debug("BG kill event: " .. table.concat(parts, ", "))
end

local function OnDuelStarted()
    duelActive = true
    Debug("duel started")
    Emit("duel_start")
end

-- ESO: duelResult is DUEL_RESULT_WON or DUEL_RESULT_FORFEIT; wasLocalPlayersResult says whether
-- that result belongs to you (you won / you forfeited) or to your opponent.
local function OnDuelFinished(_, duelResult, wasLocalPlayersResult, ...)
    local won
    if duelResult == DUEL_RESULT_FORFEIT then
        won = not wasLocalPlayersResult
    else
        won = wasLocalPlayersResult and true or false
    end
    local extra = {}
    for i = 1, select("#", ...) do extra[#extra + 1] = tostring((select(i, ...))) end
    Debug(string.format("duel finished: result=%s mine=%s -> %s (%s)", tostring(duelResult),
        tostring(wasLocalPlayersResult), won and "WON" or "LOST", table.concat(extra, ", ")))
    duelActive = false
    showUntil = math.max(showUntil, Now() + SHOW_AFTER_DUEL_MS)
    Emit(won and "duel_won" or "duel_lost")
end

local function RunDuelTest(rest)
    local outcome, secs = rest:match("^(%a*)%s*(%d*)$")
    local won = outcome ~= "lose" and outcome ~= "lost"
    secs = math.max(1, math.min(tonumber(secs) or 8, 600))
    showUntil = Now() + (secs + 10) * 1000
    UpdateVisibility()
    Print(string.format("test duel: starts now, %s in %d s", won and "you win" or "you lose", secs))
    Emit("duel_start")
    zo_callLater(function()
        Print("test duel over: " .. (won and "won" or "lost"))
        Emit(won and "duel_won" or "duel_lost")
    end, secs * 1000)
end

local function RunTest(arg)
    showUntil = Now() + SHOW_AFTER_TEST_MS
    UpdateVisibility()
    local sub, rest = arg:match("^(%S*)%s*(.-)$")
    if sub == "duel" then
        RunDuelTest(rest)
        return
    end
    if arg == "death" then
        Print("test: death")
        Emit("death")
        return
    end
    if testRunning then Print("a test is already running") return end
    local n = tonumber(arg) or 3
    n = math.max(1, math.min(n, 20))
    testRunning = true
    Print(string.format("test: %d kills, 2 s apart. The app should save a %dx clip about 10 s after the last one.", n, n))
    for i = 1, n do
        zo_callLater(function()
            Emit("test")
            Print(string.format("test kill %d/%d", i, n))
            if i == n then testRunning = false end
        end, (i - 1) * 2000 + 50)
    end
end

local function Status()
    Print(string.format("strip %s, kills count in: %s, size %d at %d,%d, debug %s, seq %d",
        (win and not win:IsHidden()) and "shown" or "hidden", sv.where, sv.size, sv.x, sv.y,
        sv.debug and "on" or "off", seq))
    Print("/hr test [n]  - fake n kills 2 s apart (default 3); shows the strip for 60 s")
    Print("/hr test death - fake a death")
    Print("/hr test duel [win|lose] [seconds] - fake a duel (default: win after 8 s)")
    Print("/hr where bg|pvp|all - where real kills count (default bg)")
    Print("/hr always - toggle showing the strip everywhere")
    Print("/hr size <n>, /hr pos <x> <y>, /hr reset - strip size and position")
    Print("/hr debug - print every killing blow and death the addon sees")
end

local function Slash(args)
    local cmd, rest = (args or ""):lower():match("^%s*(%S*)%s*(.-)%s*$")
    if cmd == "test" then
        RunTest(rest)
    elseif cmd == "debug" then
        sv.debug = not sv.debug
        Print("debug " .. (sv.debug and "on" or "off"))
    elseif cmd == "where" then
        if rest == "bg" or rest == "pvp" or rest == "all" then
            sv.where = rest
            Print("kills count in: " .. rest)
            UpdateVisibility()
        else
            Print("use /hr where bg, /hr where pvp or /hr where all")
        end
    elseif cmd == "always" then
        sv.always = not sv.always
        Print("strip shown everywhere: " .. (sv.always and "yes" or "no"))
        UpdateVisibility()
    elseif cmd == "size" then
        local n = tonumber(rest)
        if n and n >= 2 and n <= 40 then sv.size = math.floor(n); Layout(); Print("size " .. sv.size)
        else Print("use /hr size 2-40") end
    elseif cmd == "pos" then
        local x, y = rest:match("^(-?%d+)%s+(-?%d+)$")
        if x then sv.x, sv.y = tonumber(x), tonumber(y); Layout(); Print("position " .. sv.x .. "," .. sv.y)
        else Print("use /hr pos <x> <y>") end
    elseif cmd == "reset" then
        sv.size, sv.x, sv.y = defaults.size, defaults.x, defaults.y
        Layout()
        Print("size and position reset")
    else
        Status()
    end
end

local function OnLoaded(_, name)
    if name ~= ADDON then return end
    EVENT_MANAGER:UnregisterForEvent(ADDON, EVENT_ADD_ON_LOADED)
    sv = ZO_SavedVars:NewAccountWide("HighlightReelSV", 1, nil, defaults)
    BuildUI()

    EVENT_MANAGER:RegisterForEvent(ADDON .. "KB", EVENT_COMBAT_EVENT, OnKillingBlow)
    EVENT_MANAGER:AddFilterForEvent(ADDON .. "KB", EVENT_COMBAT_EVENT,
        REGISTER_FILTER_COMBAT_RESULT, ACTION_RESULT_KILLING_BLOW)
    EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_PLAYER_DEAD, OnPlayerDead)
    if EVENT_DUEL_STARTED then
        EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_DUEL_STARTED, OnDuelStarted)
        EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_DUEL_FINISHED, OnDuelFinished)
    end
    if EVENT_BATTLEGROUND_KILL then
        EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_BATTLEGROUND_KILL, OnBattlegroundKill)
    end
    EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_PLAYER_ACTIVATED, function()
        recentTargets = {}
        UpdateVisibility()
    end)
    -- Hide the strip again once a test's 60 s are over.
    EVENT_MANAGER:RegisterForUpdate(ADDON .. "Vis", 1000, UpdateVisibility)

    SLASH_COMMANDS["/hr"] = Slash
    SLASH_COMMANDS["/highlightreel"] = Slash
end

EVENT_MANAGER:RegisterForEvent(ADDON, EVENT_ADD_ON_LOADED, OnLoaded)
