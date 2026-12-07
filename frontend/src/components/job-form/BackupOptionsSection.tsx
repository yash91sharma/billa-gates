import FieldLabel, { helpId, labelId } from '../FieldLabel'
import { Switch } from '../ui/switch'
import { JOB_FORM_HELP, JOB_FORM_INPUT_CLS } from './jobFormHelp'
import {
  PACK_SIZE_MAX_MIB,
  PACK_SIZE_MIN_MIB,
  TIMEOUT_HOURS_MAX,
  TIMEOUT_HOURS_MIN,
} from './jobFormValidation'

export interface BackupOptionsSectionProps {
  excludePatterns: string
  onExcludePatternsChange: (v: string) => void
  excludeIfPresent: string
  onExcludeIfPresentChange: (v: string) => void
  excludeCaches: boolean
  onExcludeCachesChange: (v: boolean) => void
  oneFileSystem: boolean
  onOneFileSystemChange: (v: boolean) => void
  noScan: boolean
  onNoScanChange: (v: boolean) => void
  tagsText: string
  onTagsTextChange: (v: string) => void
  compression: string
  onCompressionChange: (v: string) => void
  packSizeText: string
  onPackSizeTextChange: (v: string) => void
  readConcurrencyText: string
  onReadConcurrencyTextChange: (v: string) => void
  timeoutHoursText: string
  onTimeoutHoursTextChange: (v: string) => void
}

export default function BackupOptionsSection(props: BackupOptionsSectionProps) {
  return (
    <section>
      <h2 className="font-heading mb-3 text-base font-medium">Backup Options</h2>
      <div className="space-y-3">
        <div>
          <FieldLabel htmlFor="exclude-patterns" help={JOB_FORM_HELP.excludePatterns} />
          <textarea
            id="exclude-patterns"
            value={props.excludePatterns}
            onChange={(e) => props.onExcludePatternsChange(e.target.value)}
            rows={3}
            placeholder={'*.tmp\nnode_modules/'}
            aria-describedby={helpId('exclude-patterns')}
            className={`${JOB_FORM_INPUT_CLS} h-auto py-2 font-mono`}
          />
        </div>

        <div>
          <FieldLabel htmlFor="exclude-if-present" help={JOB_FORM_HELP.excludeIfPresent} />
          <textarea
            id="exclude-if-present"
            value={props.excludeIfPresent}
            onChange={(e) => props.onExcludeIfPresentChange(e.target.value)}
            rows={2}
            placeholder={'.nobackup'}
            aria-describedby={helpId('exclude-if-present')}
            className={`${JOB_FORM_INPUT_CLS} h-auto py-2 font-mono`}
          />
        </div>

        <div className="flex items-center gap-2.5">
          <Switch
            id="exclude-caches"
            checked={props.excludeCaches}
            onCheckedChange={props.onExcludeCachesChange}
            aria-labelledby={labelId('exclude-caches')}
            aria-describedby={helpId('exclude-caches')}
          />
          <FieldLabel
            htmlFor="exclude-caches"
            help={JOB_FORM_HELP.excludeCaches}
            variant="inline"
          />
        </div>

        <div className="flex items-center gap-2.5">
          <Switch
            id="one-file-system"
            checked={props.oneFileSystem}
            onCheckedChange={props.onOneFileSystemChange}
            aria-labelledby={labelId('one-file-system')}
            aria-describedby={helpId('one-file-system')}
          />
          <FieldLabel
            htmlFor="one-file-system"
            help={JOB_FORM_HELP.oneFileSystem}
            variant="inline"
          />
        </div>

        <div className="flex items-center gap-2.5">
          <Switch
            id="no-scan"
            checked={props.noScan}
            onCheckedChange={props.onNoScanChange}
            aria-labelledby={labelId('no-scan')}
            aria-describedby={helpId('no-scan')}
          />
          <FieldLabel htmlFor="no-scan" help={JOB_FORM_HELP.noScan} variant="inline" />
        </div>

        <div>
          <FieldLabel htmlFor="job-tags" help={JOB_FORM_HELP.tags} />
          <input
            id="job-tags"
            type="text"
            value={props.tagsText}
            onChange={(e) => props.onTagsTextChange(e.target.value)}
            placeholder="daily, important"
            aria-describedby={helpId('job-tags')}
            className={JOB_FORM_INPUT_CLS}
          />
        </div>

        <div>
          <FieldLabel htmlFor="job-compression" help={JOB_FORM_HELP.compression} />
          <select
            id="job-compression"
            value={props.compression}
            onChange={(e) => props.onCompressionChange(e.target.value)}
            aria-describedby={helpId('job-compression')}
            className={`${JOB_FORM_INPUT_CLS} bg-background`}
          >
            <option value="">Default (auto)</option>
            <option value="auto">auto</option>
            <option value="off">off</option>
            <option value="fastest">fastest</option>
            <option value="better">better</option>
            <option value="max">max</option>
          </select>
        </div>

        <div>
          <FieldLabel htmlFor="job-pack-size" help={JOB_FORM_HELP.packSize} />
          <input
            id="job-pack-size"
            type="number"
            min={PACK_SIZE_MIN_MIB}
            max={PACK_SIZE_MAX_MIB}
            value={props.packSizeText}
            onChange={(e) => props.onPackSizeTextChange(e.target.value)}
            placeholder="16"
            aria-describedby={helpId('job-pack-size')}
            className={JOB_FORM_INPUT_CLS}
          />
        </div>

        <div>
          <FieldLabel htmlFor="job-read-concurrency" help={JOB_FORM_HELP.readConcurrency} />
          <input
            id="job-read-concurrency"
            type="number"
            min={1}
            value={props.readConcurrencyText}
            onChange={(e) => props.onReadConcurrencyTextChange(e.target.value)}
            aria-describedby={helpId('job-read-concurrency')}
            className={JOB_FORM_INPUT_CLS}
          />
        </div>

        <div>
          <FieldLabel htmlFor="job-timeout-hours" help={JOB_FORM_HELP.timeoutHours} />
          <input
            id="job-timeout-hours"
            type="number"
            min={TIMEOUT_HOURS_MIN}
            max={TIMEOUT_HOURS_MAX}
            value={props.timeoutHoursText}
            onChange={(e) => props.onTimeoutHoursTextChange(e.target.value)}
            placeholder="24"
            aria-describedby={helpId('job-timeout-hours')}
            className={JOB_FORM_INPUT_CLS}
          />
        </div>
      </div>
    </section>
  )
}
