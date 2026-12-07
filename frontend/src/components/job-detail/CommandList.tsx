import type { JobCommand } from '../../lib/types'

/** Renders the server's command strings verbatim.
 *
 * Nothing here re-assembles a command line from job fields: the whole value of
 * this section is that it cannot disagree with the runner, and a second
 * assembly site in the browser would break that on the first flag added.
 */
export default function CommandList({ commands }: { commands: JobCommand[] }) {
  return (
    <ol className="space-y-4">
      {commands.map((c) => (
        <li key={c.step} className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="text-sm font-semibold">{c.title}</h3>
            {!c.runs && (
              // A step the job's own configuration turns off. Saying so beats
              // printing a command line that never executes.
              <span className="bg-muted text-muted-foreground rounded-sm px-2 py-0.5 text-xs">
                does not run
              </span>
            )}
          </div>
          <p className="text-xs text-muted-foreground">{c.description}</p>
          {c.command === null ? (
            <p className="text-xs text-muted-foreground italic">{c.condition}</p>
          ) : (
            <>
              <pre className="bg-muted rounded-sm p-3 text-xs overflow-x-auto">
                {/* The environment the subprocess is given. The password is a
                  label, not the value — the API never returns it. */}
                {Object.entries(c.env).map(([k, v]) => (
                  <span key={k} className="block text-muted-foreground">{`${k}=${v}`}</span>
                ))}
                <code className="block">{c.command}</code>
              </pre>
              {c.condition && <p className="text-xs text-muted-foreground italic">{c.condition}</p>}
            </>
          )}
        </li>
      ))}
    </ol>
  )
}
