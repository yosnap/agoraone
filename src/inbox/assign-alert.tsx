import { useEffect, useState } from 'react';
import { assignAlert, assignOptions, getAlertsWatchSettings, type WatchedAlert } from '../api/central-alerts';
import { ModernSelect } from '../ui/modern-select';

/** «Asignar a…» for one alert of Central: the pick freezes that errand in the core (the settings stay as they are) and the card
 *  shows it exactly before anything is sent. The button sits to the right of the select, never glued to it. */
export function AssignAlert({ alertKey, busy, onFrozen, onError }: { alertKey: string; busy: boolean; onFrozen: (alert: WatchedAlert) => void; onError: (message: string) => void }) {
  const [bots, setBots] = useState<{ id: string; name: string }[]>([]);
  const [choice, setChoice] = useState('');
  const [working, setWorking] = useState(false);
  useEffect(() => { getAlertsWatchSettings().then(settings => setBots(settings.available)).catch(() => setBots([])); }, []);
  const options = assignOptions(bots);
  const assign = async () => {
    setWorking(true);
    try { onFrozen((await assignAlert(alertKey, choice)).alert); }
    catch (failure) { onError(failure instanceof Error ? failure.message : 'No se pudo asignar.'); }
    finally { setWorking(false); }
  };
  return <div className="assign-alert">
    <ModernSelect value={choice} onChange={setChoice} options={[{ value: '', label: 'Asignar a…' }, ...options]} disabled={busy || working}/>
    <button type="button" className="button" disabled={busy || working || !choice} onClick={() => void assign()}>Preparar encargo</button>
  </div>;
}
