import { useRef, useState } from 'react';
import { getIssueVisibility, visibilityWarning } from '../api/central-alerts';

/** Before «Crear la issue»: warns when the repository is public or could not be checked. Never blocks anything. */
export function IssueVisibilityNotice({ alertKey }: { alertKey: string }) {
  const [text, setText] = useState('');
  const asked = useRef(false);
  if (!asked.current) {
    asked.current = true;
    getIssueVisibility(alertKey).then(found => setText(visibilityWarning(found.visibility))).catch(() => setText(visibilityWarning(null)));
  }
  return text ? <p className="fiscal-warning" role="note">{text}</p> : null;
}
