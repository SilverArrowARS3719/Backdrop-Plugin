import type { EngineInterface, Register, ThemeColors, ThemeSetArgs } from 'claude-code'

import { makeColors } from './make-colors.js'

// Each painting ships twice in backgrounds/, both made by scripts/painter.py:
//   <name>.svg   the full-quality painting with twinkling stars, drawn by the hook below (the default, "live")
//   <name>.json  a flatter still version the app draws by itself ("still")
// and backgrounds/palettes.json gives each one matching app colours: tinted panels and sidebar, and
// the one part of a look the app keeps on an empty new chat, before any plugin code runs.
type Mode = 'still' | 'live'

const LIVE = 'backdrops-painting'

// The live painting being shown. A module variable: rebuilt by show() on each start or reload.
let liveSvg: string | undefined
let liveName = ''

const dir = ($: EngineInterface) => `${$.plugin.root}/backgrounds`

const colorsFor = async ($: EngineInterface, scene: string): Promise<{ colors?: ThemeColors; shade?: string }> => {
  try {
    const all = JSON.parse(await $.fs.read(`${dir($)}/palettes.json`))
    const { accent, ...anchors } = all[scene]
    const { theme } = makeColors({ label: `Backdrops: ${scene}`, only: 'dark', roles: { accent }, dark: { gray: { anchors } } })
    return { colors: theme, shade: anchors['surface-0'] }
  } catch {
    return {} // no palette: the painting alone, in the app's own colours
  }
}

const sceneNames = async ($: EngineInterface) =>
  (await $.fs.list(dir($)))
    .filter(f => f.kind === 'file' && f.name.endsWith('.json') && f.name !== 'palettes.json')
    .map(f => f.name.slice(0, -5))
    .sort()

const settings = async ($: EngineInterface) => {
  const names = await sceneNames($)
  const saved = await $.store.get('scene')
  const mode = await $.store.get('mode')
  return {
    names,
    scene: typeof saved === 'string' && names.includes(saved) ? saved : names[0],
    mode: (mode === 'still' ? 'still' : 'live') as Mode,
    isOff: (await $.store.get('off')) === true,
  }
}

const show = async ($: EngineInterface, scene: string, mode: Mode) => {
  let look: ThemeSetArgs
  const { colors, shade } = await colorsFor($, scene)
  // No blur: a blurred panel smears the painting into a fog. A light veil in the painting's own darkest
  // colour keeps text readable instead.
  const glass = { blur: 0, opacity: 0.35, ...(shade ? { tint: shade } : {}) }
  if (mode === 'live') {
    liveSvg = await $.fs.read(`${dir($)}/${scene}.svg`)
    liveName = scene
    look = { colors, backdrop: { scene: LIVE, glass } }
  } else {
    liveSvg = undefined
    look = { colors, backdrop: { vector: JSON.parse(await $.fs.read(`${dir($)}/${scene}.json`)) } }
  }
  try {
    const set = await $.theme.set(look)
    return set.isDrawn ? undefined : set.reason
  } catch (err) {
    // Usually a session with nothing to draw on, such as claude -p; say what the app said either way.
    const why = err instanceof Error ? err.message : String(err)
    if (why.includes('$.theme')) return 'Nothing to draw on here: backdrops show in the Claude desktop app, not a terminal.'
    return `The app refused the backdrop: ${why}`
  }
}

// What this chat last drew, such as "volcano/live", or "" when it drew nothing.
let drawn = ''

const sync = async ($: EngineInterface) => {
  const { scene, mode, isOff } = await settings($)
  const want = isOff || scene === undefined ? 'off' : `${scene}/${mode}`
  if (want === drawn) return
  if (want === 'off') {
    liveSvg = undefined
    try {
      await $.theme.clear()
    } catch {
      // Nothing to clear where nothing draws.
    }
    drawn = want
    return
  }
  const problem = await show($, scene!, mode)
  drawn = problem === undefined ? want : '' // try again next message, e.g. once a window is attached
  $.ui.status(problem)
}

const label = (name: string) => name.replace(/-/g, ' ')

const help = (names: string[]) =>
  [
    `Backdrops (${names.length}): ${names.join(', ')}`,
    'Use: /backdrop <name> · next · prev · random · still · live · off · on',
    'live (default) is the full-quality painting; still is a flatter version the app draws itself.',
  ].join('\n')

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'backdrop', description: 'Choose a painted backdrop, or turn it off' })
    await sync($)
    return next(e)
  })

  // The app's colours are shared by every chat, but each chat draws its own painting. So before each
  // message, a chat catches up with the latest pick made in any other chat.
  on('prompt.submit', async ($, e, next) => {
    await sync($)
    return next(e)
  })

  on('command.run', { command: 'backdrop' }, async ($, e) => {
    const arg = e.args.trim().toLowerCase().replace(/\s+/g, '-')
    const { names, scene: current, mode, isOff } = await settings($)
    if (current === undefined) return { text: `No paintings found in ${dir($)}.` }

    if (arg === '' || arg === 'list' || arg === 'help') {
      let version = '?'
      try {
        version = JSON.parse(await $.fs.read(`${$.plugin.root}/.claude-plugin/plugin.json`)).version
      } catch {
        // shown as ?
      }
      return { text: `Backdrops ${version}. Now: ${label(current)} (${isOff ? 'off' : mode})\n${help(names)}` }
    }
    if (arg === 'off') {
      await $.store.set('off', true)
      liveSvg = undefined
      try {
        await $.theme.clear()
      } catch {
        // Nothing to clear where nothing draws.
      }
      drawn = 'off'
      return { text: 'Backdrop off. Type /backdrop on to bring it back.' }
    }

    let scene = current
    let nextMode = mode
    const i = names.indexOf(current)
    if (arg === 'next') scene = names[(i + 1) % names.length]
    else if (arg === 'prev' || arg === 'previous' || arg === 'back') scene = names[(i + names.length - 1) % names.length]
    else if (arg === 'random') scene = names[Math.floor(Math.random() * names.length)]
    else if (arg === 'still' || arg === 'live') nextMode = arg
    else if (names.includes(arg)) scene = arg
    else if (arg !== 'on') return { text: `There is no backdrop called "${arg}".\n${help(names)}` }

    await $.store.set('scene', scene)
    await $.store.set('mode', nextMode)
    await $.store.set('off', false)
    const problem = await show($, scene, nextMode)
    drawn = problem === undefined ? `${scene}/${nextMode}` : ''
    $.ui.status(problem)
    return { text: problem ?? `Backdrop: ${label(scene)} (${nextMode})` }
  })

  on('ui.render', { component: 'Backdrop' }, ($, e, next) => {
    // Every plugin's hook hears every backdrop: draw only our own.
    if ((e.surface !== 'desktop' && e.surface !== 'mobile') || e.props.scene !== LIVE || liveSvg === undefined) return next(e)
    const { Svg } = $.ui.resolve(e)
    return <Svg source={liveSvg} alt={`${label(liveName)}, a painted backdrop`} />
  })
}
