local action = setmetatable({}, { __index = function() return function(arg) return arg end end })
local noop = function() end
local wezterm = {
  action = action,
  on = noop,
  font = noop,
  font_with_fallback = noop,
  action_callback = function(f) return f end,
  default_wsl_domains = function() return {} end,
  home_dir = vim.fn.getcwd(),
}
package.loaded.wezterm = wezterm

for _, target in ipairs({ 'x86_64-pc-windows-msvc', 'x86_64-unknown-linux-gnu', 'aarch64-apple-darwin' }) do
  wezterm.target_triple = target
  local config = dofile('wezterm/wezterm.lua')
  local resume, split
  wezterm.run_child_process = function(args)
    resume = args
    return false
  end
  local window = { perform_action = function(_, spec) split = spec.command.args end }
  for _, binding in ipairs(config.keys) do
    if binding.key == 'e' and binding.mods == 'LEADER' then
      binding.action(window, { pane_id = function() return 23 end })
    end
  end
  local function check(args, command)
    if target:find('windows') then
      assert(args[1] == 'pwsh.exe' and args[2] == '-NoProfile' and args[3] == '-File')
      assert(args[4] == wezterm.home_dir .. '/.agent-shared/bin/git-bash.ps1')
    else
      assert(args[1] == 'bash' and #args == 3)
    end
    assert(args[#args - 1] == '-lc' and args[#args] == command)
  end
  check(resume, 'npx editprompt --resume --mux wezterm --target-pane 23')
  check(split, 'npx editprompt --editor nvim --always-copy --mux wezterm --target-pane 23')
end
