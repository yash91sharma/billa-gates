import { Eye, EyeOff } from 'lucide-react'
import AppLink from '../AppLink'
import FieldLabel, { helpId, labelId } from '../FieldLabel'
import { Switch } from '../ui/switch'
import { JOB_FORM_HELP, JOB_FORM_INPUT_CLS } from './jobFormHelp'

export interface BasicSectionProps {
  isEdit: boolean
  name: string
  onNameChange: (value: string) => void
  sourceLabel: string
  onSourceLabelChange: (value: string) => void
  sourceMounts: string[]
  destinationLabel: string
  onDestinationLabelChange: (value: string) => void
  destinationMounts: string[]
  password: string
  onPasswordChange: (value: string) => void
  showPassword: boolean
  onToggleShowPassword: () => void
  enabled: boolean
  onEnabledChange: (value: boolean) => void
}

export default function BasicSection({
  isEdit,
  name,
  onNameChange,
  sourceLabel,
  onSourceLabelChange,
  sourceMounts,
  destinationLabel,
  onDestinationLabelChange,
  destinationMounts,
  password,
  onPasswordChange,
  showPassword,
  onToggleShowPassword,
  enabled,
  onEnabledChange,
}: BasicSectionProps) {
  return (
    <section>
      <h2 className="font-heading mb-3 text-base font-medium">Basic</h2>
      <div className="space-y-3">
        <div>
          <FieldLabel htmlFor="job-name" help={JOB_FORM_HELP.name} />
          <input
            id="job-name"
            type="text"
            value={name}
            onChange={(e) => onNameChange(e.target.value)}
            disabled={isEdit}
            required
            aria-describedby={helpId('job-name')}
            className={`${JOB_FORM_INPUT_CLS} disabled:opacity-60`}
          />
          {isEdit ? (
            <p className="text-muted-foreground text-xs mt-1">
              🔒 The name cannot be changed — it names this job's repository folder at{' '}
              <code>
                /destinations/{destinationLabel}/{name}
              </code>
              . Create a new job to use a different name.
            </p>
          ) : (
            destinationLabel &&
            name && (
              <p className="text-muted-foreground text-xs mt-1">
                The repository will be created at{' '}
                <code>
                  /destinations/{destinationLabel}/{name}
                </code>
                .
              </p>
            )
          )}
        </div>

        <div>
          <FieldLabel htmlFor="source-label" help={JOB_FORM_HELP.source} />
          <select
            id="source-label"
            value={sourceLabel}
            onChange={(e) => onSourceLabelChange(e.target.value)}
            aria-describedby={helpId('source-label')}
            className={`${JOB_FORM_INPUT_CLS} bg-background`}
          >
            <option value="">Select a source…</option>
            {/* Preserve the saved label even if it's no longer in the mounts list
              (e.g. the volume was unmounted) so the user can see what it was. */}
            {sourceLabel && !sourceMounts.includes(sourceLabel) && (
              <option value={sourceLabel}>{sourceLabel} (not currently mounted)</option>
            )}
            {sourceMounts.map((label) => (
              <option key={label} value={label}>
                {label}
              </option>
            ))}
          </select>
          {sourceMounts.length === 0 && (
            <p className="text-muted-foreground text-xs mt-1">
              No source mounts configured. Add a volume under <code>/sources/&lt;label&gt;</code> in
              your docker compose.
            </p>
          )}
          {sourceLabel && (
            <p className="text-muted-foreground text-xs mt-1">
              ⚠️ The folder this job backs up must contain a <code>.billa_gates_check</code> file at
              its root: <code>{`/sources/${sourceLabel}`}</code>
            </p>
          )}
        </div>

        <div>
          <FieldLabel htmlFor="destination-label" help={JOB_FORM_HELP.destination} />
          <select
            id="destination-label"
            value={destinationLabel}
            onChange={(e) => onDestinationLabelChange(e.target.value)}
            disabled={isEdit}
            aria-describedby={helpId('destination-label')}
            className={`${JOB_FORM_INPUT_CLS} bg-background disabled:opacity-60`}
          >
            <option value="">Select a destination…</option>
            {destinationLabel && !destinationMounts.includes(destinationLabel) && (
              <option value={destinationLabel}>{destinationLabel} (not currently mounted)</option>
            )}
            {destinationMounts.map((label) => (
              <option key={label} value={label}>
                {label}
              </option>
            ))}
          </select>
          {!isEdit && destinationMounts.length === 0 && (
            <p className="text-muted-foreground text-xs mt-1">
              No destination mounts configured. Add a volume under{' '}
              <code>/destinations/&lt;label&gt;</code> in your docker compose.
            </p>
          )}
          {destinationLabel && (
            <p className="text-muted-foreground text-xs mt-1">
              ⚠️ The root directory of destination <code>{destinationLabel}</code> must contain a{' '}
              <code>.billa_gates_check</code> file.
            </p>
          )}
          {isEdit && (
            <>
              <p className="text-muted-foreground text-xs mt-1">
                This cannot be changed after creation.
              </p>
              <p className="text-muted-foreground text-xs">
                <AppLink to="/settings" className="text-primary underline">
                  Rename destination tool
                </AppLink>
                {' — use this if remounted with a new label'}
              </p>
            </>
          )}
        </div>

        <div>
          <FieldLabel htmlFor="job-password" help={JOB_FORM_HELP.password} />
          {/* The password is typed once and never echoed back by the API,
            and it addresses the repository, so it cannot be corrected
            later — the reveal toggle is the only way to confirm what was
            typed. It is pointless in edit mode, where the field is empty
            and disabled, so it is only rendered on create. */}
          <div className="relative">
            <input
              id="job-password"
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(e) => onPasswordChange(e.target.value)}
              disabled={isEdit}
              aria-describedby={helpId('job-password')}
              className={`${JOB_FORM_INPUT_CLS}${isEdit ? '' : ' pr-9'}`}
            />
            {!isEdit && (
              <button
                type="button"
                onClick={onToggleShowPassword}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                aria-pressed={showPassword}
                aria-controls="job-password"
                title={showPassword ? 'Hide password' : 'Show password'}
                className="absolute inset-y-0 right-0 flex items-center px-2 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-r"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            )}
          </div>
          {isEdit && (
            <p className="text-muted-foreground text-xs mt-1">
              🔒 The repository is encrypted with this password, so it cannot be changed. To rotate
              it, use <code>restic key</code>.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2.5">
          <Switch
            id="job-enabled"
            checked={enabled}
            onCheckedChange={onEnabledChange}
            aria-labelledby={labelId('job-enabled')}
            aria-describedby={helpId('job-enabled')}
          />
          <FieldLabel htmlFor="job-enabled" help={JOB_FORM_HELP.enabled} variant="inline" />
        </div>
      </div>
    </section>
  )
}
