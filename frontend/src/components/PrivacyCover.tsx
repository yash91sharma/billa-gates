import billaLogo from '@/assets/billa.png'

/**
 * Opaque full-screen cover rendered while the tab/PWA is hidden so the mobile
 * OS app switcher cannot capture backup jobs, schedules, or run logs.
 */
export default function PrivacyCover() {
  return (
    <div
      data-testid="privacy-cover"
      aria-hidden="true"
      className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-3 bg-background"
    >
      <img src={billaLogo} alt="" className="h-14 w-14 [image-rendering:pixelated]" />
      <span className="font-heading text-lg font-semibold tracking-tight text-foreground">
        Billa-Gates
      </span>
    </div>
  )
}
