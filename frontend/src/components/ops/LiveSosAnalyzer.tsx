import { useState } from 'react'
import { BrainCircuit, MapPin } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { readable, type LiveAnalyzeResult } from '@/types/operations'

export function LiveSosAnalyzer({
  disabled,
  onRun,
  requestApi,
}: {
  disabled: boolean
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
}) {
  const [text, setText] = useState(
    'Six people trapped upstairs after flooding near Canal Bridge, two elderly need medical help, drinking water exhausted.',
  )
  const [includeLocation, setIncludeLocation] = useState(false)
  const [latitude, setLatitude] = useState('12.9125')
  const [longitude, setLongitude] = useState('77.5082')
  const [accuracy, setAccuracy] = useState('12')
  const [result, setResult] = useState<LiveAnalyzeResult>()

  return (
    <section className="panel pad stack">
      <div className="between flex-wrap gap-2">
        <h2>
          <BrainCircuit /> Live SOS intelligence tester
        </h2>
        <span className="badge teal">Advisory only · Persisted: false</span>
      </div>
      <p className="muted">
        Runs the live Python <code>sos-en-v2</code> rule extractor and TF-IDF classifier via{' '}
        <code>POST /intelligence/analyze</code> without writing to operational reports.
      </p>
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault()
          void onRun(async () => {
            const payload = {
              schema_version: 1,
              text: text.trim(),
              locale: 'en-IN',
              location: includeLocation
                ? {
                    latitude: Number(latitude),
                    longitude: Number(longitude),
                    accuracy_m: Number(accuracy) || 25,
                    source: 'gps',
                  }
                : null,
            }
            const res = await requestApi<LiveAnalyzeResult>('/intelligence/analyze', payload, 'POST')
            setResult(res)
          })
        }}
      >
        <label>
          Fictional SOS message (en-IN)
          <textarea
            required
            rows={3}
            minLength={3}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        <label className="ops-inline-check">
          <input
            type="checkbox"
            checked={includeLocation}
            onChange={(e) => setIncludeLocation(e.target.checked)}
          />
          <MapPin className="w-4 h-4" /> Attach test device GPS coordinates (unverified device sensor)
        </label>
        {includeLocation && (
          <div className="ops-actions">
            <label>
              Latitude
              <input
                type="number"
                step="0.0001"
                value={latitude}
                onChange={(e) => setLatitude(e.target.value)}
              />
            </label>
            <label>
              Longitude
              <input
                type="number"
                step="0.0001"
                value={longitude}
                onChange={(e) => setLongitude(e.target.value)}
              />
            </label>
            <label>
              Accuracy (m)
              <input
                type="number"
                min="1"
                value={accuracy}
                onChange={(e) => setAccuracy(e.target.value)}
              />
            </label>
          </div>
        )}
        <div className="ops-actions">
          <Button type="submit" disabled={disabled || text.trim().length < 3}>
            Analyze text ({includeLocation ? 'with device GPS' : 'text only'})
          </Button>
        </div>
      </form>

      {result && (
        <div className="ops-ai-box stack-tight">
          <div className="between flex-wrap gap-2">
            <b className="teal">
              Engine {result.engine_version} · Classifier {result.classifier_version}
            </b>
            <span className="badge muted">
              Urgency cue: {Math.round(result.urgency_signal * 100)}/100 · People:{' '}
              {result.people_estimate ?? 'Unknown'}
            </span>
          </div>
          <div className="ops-tags">
            {result.needs.map((n) => (
              <span key={n} className="ops-tag teal">
                Need: {readable(n)}
              </span>
            ))}
            {result.categories.map((c) => (
              <span key={c} className="ops-tag">
                {readable(c)}
              </span>
            ))}
            <span className={`ops-tag ${result.requires_review ? 'amber' : 'teal'}`}>
              {result.requires_review ? 'Human review required' : 'Standard review'}
            </span>
          </div>
          {result.location_status && (
            <small className="muted">
              Location classification: <b>{readable(result.location_status)}</b> · Device GPS:{' '}
              {result.device_location_present ? 'Yes' : 'No'} · Site in text:{' '}
              {result.reported_incident_location_present ? 'Yes' : 'No'} · Verified location:{' '}
              {result.verified_location ? 'Yes' : 'No (unverified)'}
            </small>
          )}
          {result.findings.length > 0 && (
            <div className="stack-tight">
              <small className="muted">Extracted rule spans:</small>
              {result.findings.map((f, idx) => (
                <small key={idx}>
                  <b>
                    {readable(f.field)} ({f.status}):
                  </b>{' '}
                  “{f.snippet}” — {f.reason}
                </small>
              ))}
            </div>
          )}
          {result.contradictions.length > 0 && (
            <small className="amber">
              Contradictions: {result.contradictions.map(readable).join(', ')}
            </small>
          )}
          {result.review_reasons.length > 0 && (
            <small className="amber">Review triggers: {result.review_reasons.join(' · ')}</small>
          )}
          <small className="muted">
            ML labels:{' '}
            {result.classifier_abstention
              ? `Abstained (${result.classifier_abstention})`
              : result.classifier_labels.join(', ') || 'None'}
          </small>
          <small className="muted">Limitations: {result.limitations}</small>
        </div>
      )}
    </section>
  )
}
