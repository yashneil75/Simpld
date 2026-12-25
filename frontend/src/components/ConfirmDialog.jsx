import { useEffect, useRef } from 'react';

export default function ConfirmDialog({ ask, onResolve }) {
  const ref = useRef(null);
  const never = useRef(null);

  useEffect(() => {
    if (ask) {
      if (never.current) never.current.checked = false;
      ref.current.returnValue = '';
      if (!ref.current.open) ref.current.showModal();
      // autoFocus only applies on mount; the dialog stays mounted.
      ref.current.querySelector('button[value="cancel"]')?.focus();
    } else {
      ref.current?.close();
    }
  }, [ask]);

  return (
    <dialog
      ref={ref}
      className="dialog is-confirm"
      aria-labelledby="confirm-title"
      aria-describedby="confirm-body"
      onClose={() => onResolve(ref.current?.returnValue === 'delete', never.current?.checked)}
    >
      <form method="dialog">
        <div className="confirm-body">
          <h2 id="confirm-title">{ask?.title}</h2>
          <p id="confirm-body">{ask?.text}</p>
          {ask?.allowOptOut && (
            <label className="check-row">
              <input ref={never} type="checkbox" />
              Don’t ask me again
            </label>
          )}
        </div>
        <div className="confirm-actions">
          <button type="submit" className="btn" value="cancel" autoFocus>Cancel</button>
          <button type="submit" className="btn btn-danger" value="delete">{ask?.action ?? 'Delete'}</button>
        </div>
      </form>
    </dialog>
  );
}
