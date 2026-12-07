import FieldLabel, { helpId } from '../FieldLabel'
import { JOB_FORM_HELP, JOB_FORM_INPUT_CLS } from './jobFormHelp'

export interface RetentionSectionProps {
  expanded: boolean
  onToggleExpanded: () => void
  keepLast: string
  onKeepLastChange: (v: string) => void
  keepHourly: string
  onKeepHourlyChange: (v: string) => void
  keepDaily: string
  onKeepDailyChange: (v: string) => void
  keepWeekly: string
  onKeepWeeklyChange: (v: string) => void
  keepMonthly: string
  onKeepMonthlyChange: (v: string) => void
  keepYearly: string
  onKeepYearlyChange: (v: string) => void
  keepWithin: string
  onKeepWithinChange: (v: string) => void
  keepWithinHourly: string
  onKeepWithinHourlyChange: (v: string) => void
  keepWithinDaily: string
  onKeepWithinDailyChange: (v: string) => void
  keepWithinWeekly: string
  onKeepWithinWeeklyChange: (v: string) => void
  keepWithinMonthly: string
  onKeepWithinMonthlyChange: (v: string) => void
  keepWithinYearly: string
  onKeepWithinYearlyChange: (v: string) => void
}

export default function RetentionSection(props: RetentionSectionProps) {
  return (
    <section>
      <button
        type="button"
        onClick={props.onToggleExpanded}
        className="font-heading w-full py-1 text-left text-base font-medium"
      >
        Retention Policy
      </button>
      {props.expanded && (
        <div className="space-y-3 mt-3">
          <p className="text-xs text-muted-foreground">
            Controls how many backup snapshots this job keeps in the repository (via{' '}
            <code>restic forget</code>). This is separate from run history, which is capped globally
            on the Settings page under "Keep last runs".
          </p>
          <div className="bg-warning/15 border border-warning/40 rounded-sm p-3 text-xs mt-2">
            ⚠️ <strong>Important:</strong> Restic retention policies (forgetting snapshots) only
            remove snapshot metadata reference points. They <strong>do not</strong> automatically
            free physical disk space. To reclaim physical space and prevent silent disk
            accumulation, you must manually run a Prune operation from the Job Details page.
          </div>
          {(
            [
              ['retain-keep-last', props.keepLast, props.onKeepLastChange, JOB_FORM_HELP.keepLast],
              [
                'retain-keep-hourly',
                props.keepHourly,
                props.onKeepHourlyChange,
                JOB_FORM_HELP.keepHourly,
              ],
              [
                'retain-keep-daily',
                props.keepDaily,
                props.onKeepDailyChange,
                JOB_FORM_HELP.keepDaily,
              ],
              [
                'retain-keep-weekly',
                props.keepWeekly,
                props.onKeepWeeklyChange,
                JOB_FORM_HELP.keepWeekly,
              ],
              [
                'retain-keep-monthly',
                props.keepMonthly,
                props.onKeepMonthlyChange,
                JOB_FORM_HELP.keepMonthly,
              ],
              [
                'retain-keep-yearly',
                props.keepYearly,
                props.onKeepYearlyChange,
                JOB_FORM_HELP.keepYearly,
              ],
            ] as const
          ).map(([id, val, setter, help]) => (
            <div key={id}>
              <FieldLabel htmlFor={id} help={help} />
              <input
                id={id}
                type="number"
                value={val}
                onChange={(e) => setter(e.target.value)}
                aria-describedby={helpId(id)}
                className={JOB_FORM_INPUT_CLS}
                min={1}
                max={9999}
              />
            </div>
          ))}
          {(
            [
              [
                'retain-keep-within',
                props.keepWithin,
                props.onKeepWithinChange,
                JOB_FORM_HELP.keepWithin,
              ],
              [
                'retain-keep-within-hourly',
                props.keepWithinHourly,
                props.onKeepWithinHourlyChange,
                JOB_FORM_HELP.keepWithinHourly,
              ],
              [
                'retain-keep-within-daily',
                props.keepWithinDaily,
                props.onKeepWithinDailyChange,
                JOB_FORM_HELP.keepWithinDaily,
              ],
              [
                'retain-keep-within-weekly',
                props.keepWithinWeekly,
                props.onKeepWithinWeeklyChange,
                JOB_FORM_HELP.keepWithinWeekly,
              ],
              [
                'retain-keep-within-monthly',
                props.keepWithinMonthly,
                props.onKeepWithinMonthlyChange,
                JOB_FORM_HELP.keepWithinMonthly,
              ],
              [
                'retain-keep-within-yearly',
                props.keepWithinYearly,
                props.onKeepWithinYearlyChange,
                JOB_FORM_HELP.keepWithinYearly,
              ],
            ] as const
          ).map(([id, val, setter, help]) => (
            <div key={id}>
              <FieldLabel htmlFor={id} help={help} />
              <input
                id={id}
                type="text"
                value={val}
                onChange={(e) => setter(e.target.value)}
                aria-describedby={helpId(id)}
                className={JOB_FORM_INPUT_CLS}
                placeholder={help.example}
              />
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
