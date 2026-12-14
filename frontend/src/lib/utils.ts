import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'
export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs))
export const pct = (value: number) => Math.round(value * 100) + '%'
export const clock = (value: string) => value.slice(11, 16)
export const day = (value: string) =>
  new Date(value).toLocaleDateString('en-GB', {
    timeZone: 'UTC',
    year: 'numeric',
    day: 'numeric',
    month: 'short',
  })
export const words = (value: string) => value.replaceAll('_', ' ').replace(/^./, (a) => a.toUpperCase())
export const code = (id: string) => id.slice(-3)
export const go = (screen: string, id?: string) => {
  location.hash = screen + (id ? '/' + id : '')
}
