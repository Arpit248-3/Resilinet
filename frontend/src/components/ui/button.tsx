import { type ComponentProps } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '@/lib/utils'

const variants = cva(
  'btn inline-flex shrink-0 items-center justify-center gap-2 font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60',
  {
    variants: {
      variant: {
        default: 'btn-primary',
        outline: 'btn-outline',
        ghost: 'btn-ghost',
        destructive: 'btn-danger',
      },
      size: { default: 'btn-normal', sm: 'btn-small', icon: 'btn-icon' },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
)
export function Button({
  variant,
  size,
  className,
  type = 'button',
  ...props
}: ComponentProps<'button'> & VariantProps<typeof variants>) {
  return (
    <button
      data-slot="button"
      type={type}
      className={cn(variants({ variant, size }), className)}
      {...props}
    />
  )
}
