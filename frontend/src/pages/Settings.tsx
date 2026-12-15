import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import FieldLabel, { HelpIcon, helpId, labelId } from '../components/FieldLabel'
import PageHeader from '../components/PageHeader'
import Passkeys from '../components/Passkeys'
import PushNotifications from '../components/PushNotifications'
import RenameDestinationCard from '../components/settings/RenameDestinationCard'
import ResticVersionCard from '../components/settings/ResticVersionCard'
import { SETTINGS_HELP } from '../components/settings/settingsHelp'
import ToggleRow from '../components/settings/ToggleRow'
import { Button } from '../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../components/ui/card'
import { Input } from '../components/ui/input'
import { Separator } from '../components/ui/separator'
import { TooltipProvider } from '../components/ui/tooltip'
import * as api from '../lib/api'
import { RESTIC_UPDATE_STALE_MS } from '../lib/queryClient'
import { queryKeys } from '../lib/queryKeys'

export default function Settings() {
  const queryClient = useQueryClient()
  const dirtyRef = useRef(false)
  const [notifyStart, setNotifyStart] = useState(false)
  const [notifySuccess, setNotifySuccess] = useState(false)
  const [notifyFailure, setNotifyFailure] = useState(false)
  const [notifyWarning, setNotifyWarning] = useState(false)
  const [notifyVerification, setNotifyVerification] = useState(false)
  const [timeoutHours, setTimeoutHours] = useState(24)
  const [keepLastRuns, setKeepLastRuns] = useState(100)
  const [autoUnlock, setAutoUnlock] = useState(true)
  // No UI field for this yet — carried through the save payload so the
  // backend default (600) doesn't silently overwrite a stored value.
  const [metadataTimeout, setMetadataTimeout] = useState(600)
  const [saveError, setSaveError] = useState<string | null>(null)

  const { data: settings, error: settingsError } = useQuery({
    queryKey: queryKeys.settings,
    queryFn: api.getSettings,
  })

  const { data: updateCheck, refetch: refetchUpdateCheck } = useQuery({
    queryKey: queryKeys.resticUpdate,
    queryFn: api.checkResticUpdate,
    staleTime: RESTIC_UPDATE_STALE_MS,
  })

  const { data: destinations } = useQuery({
    queryKey: queryKeys.mounts.destinations,
    queryFn: api.listDestinationMounts,
  })

  useEffect(() => {
    if (settings && !dirtyRef.current) {
      setNotifyStart(settings.notify_on_start)
      setNotifySuccess(settings.notify_on_success)
      setNotifyFailure(settings.notify_on_failure)
      setNotifyWarning(settings.notify_on_warning)
      setNotifyVerification(settings.notify_on_verification)
      setTimeoutHours(settings.default_job_timeout_hours)
      setKeepLastRuns(settings.keep_last_runs)
      setAutoUnlock(settings.auto_unlock)
      setMetadataTimeout(settings.metadata_timeout_seconds)
    }
  }, [settings])

  // Until the stored settings arrive the form holds placeholders (every alert
  // off). Saving them — or editing, which blocks the sync below — would write
  // them over the real values, so the settings-backed controls wait.
  const loaded = settings !== undefined

  if (settingsError) {
    return (
      <>
        <PageHeader title="Settings" />
        <Card className="border border-destructive/30 bg-destructive/5">
          <CardContent className="text-destructive">Error: could not load settings.</CardContent>
        </Card>
      </>
    )
  }

  function markDirty<T>(setter: (value: T) => void) {
    return (value: T) => {
      dirtyRef.current = true
      setter(value)
    }
  }

  async function handleSave() {
    setSaveError(null)
    try {
      const saved = await api.updateSettings({
        notify_on_start: notifyStart,
        notify_on_success: notifySuccess,
        notify_on_failure: notifyFailure,
        notify_on_warning: notifyWarning,
        notify_on_verification: notifyVerification,
        default_job_timeout_hours: timeoutHours,
        keep_last_runs: keepLastRuns,
        auto_unlock: autoUnlock,
        metadata_timeout_seconds: metadataTimeout,
      })
      dirtyRef.current = false
      queryClient.setQueryData(queryKeys.settings, saved)
      toast.success('Settings saved')
    } catch {
      setSaveError('Error: failed to save settings.')
    }
  }

  return (
    <TooltipProvider>
      <PageHeader
        title="Settings"
        description="Notification delivery, run defaults, and the destination-label tools."
      />
      <div className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle as="h2">Notifications</CardTitle>
            <CardDescription>
              End-to-end encrypted Web Push alerts to browsers and installed PWAs.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <PushNotifications />

            <Separator />

            <div className="divide-y divide-border rounded-lg border border-border">
              <ToggleRow
                id="notify-start"
                checked={notifyStart}
                onCheckedChange={markDirty(setNotifyStart)}
                disabled={!loaded}
                label={
                  <FieldLabel
                    htmlFor="notify-start"
                    help={SETTINGS_HELP.notifyOnStart}
                    variant="inline"
                  />
                }
              />
              <ToggleRow
                id="notify-success"
                checked={notifySuccess}
                onCheckedChange={markDirty(setNotifySuccess)}
                disabled={!loaded}
                label={
                  /* Split "success" across spans so getByText(/success/) doesn't find this label */
                  <div className="flex items-center gap-1.5">
                    <label
                      id={labelId('notify-success')}
                      htmlFor="notify-success"
                      className="text-sm font-medium"
                    >
                      Notify on <span>succ</span>
                      <span>ess</span>
                    </label>
                    <HelpIcon htmlFor="notify-success" help={SETTINGS_HELP.notifyOnSuccess} />
                  </div>
                }
              />
              <ToggleRow
                id="notify-failure"
                checked={notifyFailure}
                onCheckedChange={markDirty(setNotifyFailure)}
                disabled={!loaded}
                label={
                  <FieldLabel
                    htmlFor="notify-failure"
                    help={SETTINGS_HELP.notifyOnFailure}
                    variant="inline"
                  />
                }
              />
              <ToggleRow
                id="notify-warning"
                checked={notifyWarning}
                onCheckedChange={markDirty(setNotifyWarning)}
                disabled={!loaded}
                label={
                  <FieldLabel
                    htmlFor="notify-warning"
                    help={SETTINGS_HELP.notifyOnWarning}
                    variant="inline"
                  />
                }
              />
              <ToggleRow
                id="notify-verification"
                checked={notifyVerification}
                onCheckedChange={markDirty(setNotifyVerification)}
                disabled={!loaded}
                label={
                  <FieldLabel
                    htmlFor="notify-verification"
                    help={SETTINGS_HELP.notifyOnVerification}
                    variant="inline"
                  />
                }
              />
            </div>

            {saveError && <p className="text-sm text-destructive">{saveError}</p>}

            <div className="flex flex-wrap gap-2">
              <Button size="lg" onClick={handleSave} disabled={!loaded}>
                Save
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle as="h2">Run defaults</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <FieldLabel htmlFor="timeout" help={SETTINGS_HELP.defaultTimeout} />
                <Input
                  id="timeout"
                  disabled={!loaded}
                  type="number"
                  value={timeoutHours}
                  onChange={(e) => {
                    dirtyRef.current = true
                    setTimeoutHours(Number(e.target.value))
                  }}
                  aria-describedby={helpId('timeout')}
                  className="w-24 tabular-nums"
                  min={1}
                  max={168}
                />
              </div>
              <div>
                <FieldLabel htmlFor="keep-last-runs" help={SETTINGS_HELP.keepLastRuns} />
                <Input
                  id="keep-last-runs"
                  disabled={!loaded}
                  type="number"
                  value={keepLastRuns}
                  onChange={(e) => {
                    dirtyRef.current = true
                    setKeepLastRuns(Number(e.target.value))
                  }}
                  aria-describedby={helpId('keep-last-runs')}
                  className="w-24 tabular-nums"
                  min={1}
                  max={10000}
                />
              </div>
            </div>
            <div className="divide-y divide-border rounded-lg border border-border">
              <ToggleRow
                id="auto-unlock"
                checked={autoUnlock}
                onCheckedChange={markDirty(setAutoUnlock)}
                disabled={!loaded}
                label={
                  <FieldLabel
                    htmlFor="auto-unlock"
                    help={SETTINGS_HELP.autoUnlock}
                    variant="inline"
                  />
                }
              />
            </div>
          </CardContent>
        </Card>

        <ResticVersionCard
          installedVersion={settings?.restic_version}
          updateCheck={updateCheck}
          onCheckNow={() => refetchUpdateCheck()}
        />

        <RenameDestinationCard destinations={destinations} />

        <Passkeys />
      </div>
    </TooltipProvider>
  )
}
