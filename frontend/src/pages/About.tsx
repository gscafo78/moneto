import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, ChevronDown, ChevronUp, Info } from 'lucide-react'
import changelog from '../data/changelog.json'

// Generato da CHANGELOG.md con scripts/changelog_json.py: non modificare a mano
export default function About() {
  const [showOlder, setShowOlder] = useState(false)
  const releases = showOlder ? changelog : changelog.slice(0, 3)

  return (
    <div className="p-4 space-y-4">
      <Link to="/settings" className="inline-flex items-center gap-1.5 text-sm text-white/50 hover:text-white/80">
        <ArrowLeft size={16} /> Impostazioni
      </Link>

      <section className="bg-surface rounded-2xl p-4 space-y-2">
        <h1 className="text-lg font-semibold">Moneto</h1>
        <p className="text-sm text-white/50">Gestione delle spese personali, sul tuo server.</p>
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold bg-brand/20 text-brand rounded-full px-2.5 py-0.5">
          <Info size={12} /> Versione {__APP_VERSION__}
        </span>
      </section>

      <section className="bg-surface rounded-2xl p-4 space-y-4">
        <h2 className="text-sm font-semibold text-white/80 uppercase tracking-wide">Novità</h2>
        {releases.map(release => (
          <div key={release.version} className="space-y-2">
            <p className="text-sm font-medium">
              v{release.version} <span className="text-xs text-white/40">{release.date}</span>
            </p>
            {release.sections.map(section => (
              <div key={section.type}>
                <p className="text-[10px] uppercase tracking-wide text-brand">{section.type}</p>
                <ul className="list-disc list-inside text-xs text-white/60 space-y-1">
                  {section.items.map((item, i) => <li key={i}>{item}</li>)}
                </ul>
              </div>
            ))}
          </div>
        ))}
        {changelog.length > 3 && (
          <button onClick={() => setShowOlder(v => !v)} className="flex items-center gap-1 text-xs text-brand">
            {showOlder ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            {showOlder ? 'Nascondi versioni precedenti' : 'Versioni precedenti'}
          </button>
        )}
      </section>
    </div>
  )
}
