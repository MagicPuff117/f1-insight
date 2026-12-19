import {createContext, useCallback, useEffect, useMemo, useState, useContext} from 'react'
import type {ReactNode} from 'react'

export type ThemeMode = 'system' | 'light' | 'dark'

export const ThemeContext = createContext<{
  mode: ThemeMode
  setMode: (next: ThemeMode) => void
}>({mode: 'system', setMode: () => {}})

const KEY = 'f1-theme'

function systemIsDark(): boolean {
  return window.matchMedia('(prefers-color-scheme: dark)').matches
}

function readMode(): ThemeMode {
  try {
    const saved = localStorage.getItem(KEY)
    if (saved === 'system' || saved === 'light' || saved === 'dark') return saved
  } catch (e) {}
  return 'system'
}

function applyTheme(mode: ThemeMode): void {
  const dark = mode === 'dark' || (mode === 'system' && systemIsDark())
  const html = document.documentElement
  html.dataset.theme = dark ? 'dark' : 'light'
  html.style.colorScheme = dark ? 'dark' : 'light'
  const meta = document.querySelector('meta[name="theme-color"]') as HTMLMetaElement | null
  if (meta) meta.content = dark ? '#101115' : '#f2f4f7'
}

export function Theme({children}: {children: ReactNode}) {
  const [mode, setModeState] = useState<ThemeMode>(readMode)

  // Apply on mount and whenever the system preference changes while in 'system'.
  useEffect(() => {
    applyTheme(mode)
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = (e: MediaQueryListEvent) => {
      if (mode === 'system') applyTheme(mode)
    }
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [mode])

  // Persist the choice; set it synchronously so a reload immediately reads the
  // new value. The theme itself is applied right away by applyTheme(next).
  const setMode = useCallback((next: ThemeMode) => {
    setModeState(next)
    applyTheme(next)
    try {
      localStorage.setItem(KEY, next)
    } catch (e) {}
  }, [])

  const value = useMemo(() => ({mode, setMode}), [mode, setMode])

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme(): {mode: ThemeMode; setMode: (next: ThemeMode) => void} {
  return useContext(ThemeContext)
}