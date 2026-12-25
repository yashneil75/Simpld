import { useEffect, useRef } from 'react';
import { BACK, CLOSE } from './icons.jsx';

/* A native modal <dialog> (focus trap, Escape, top layer) that is open for as
 * long as it is mounted. Closing is the parent's job: Escape, the close button
 * and a click on the backdrop all call onClose, and the parent unmounts it.
 * Focus goes back to whatever opened it. The dialog's own close event is not
 * used, so React's StrictMode remount can't close it by accident. */
export default function Modal({ title, subtitle, onClose, onBack, className = '', children, footer, tabs, labelId }) {
  const ref = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;
  const headingId = labelId ?? 'modal-title';

  useEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement;
    if (!dialog.open) dialog.showModal();
    // The first visible [data-autofocus] field, else the first control in the body.
    const visible = (selector) => [...dialog.querySelectorAll(selector)].find((node) => node.offsetParent !== null);
    (visible('[data-autofocus]') ?? visible('.dialog-body button, .dialog-body input, .dialog-body textarea'))?.focus();
    return () => {
      if (dialog.open) dialog.close();
      if (opener?.isConnected) opener.focus?.();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className={`dialog ${className}`}
      aria-labelledby={headingId}
      onCancel={(event) => { event.preventDefault(); close.current(); }}
      // A press that starts and ends on the backdrop (the dialog box itself,
      // outside its content) closes it; a text selection dragged out does not.
      onMouseDown={(event) => { ref.current.pressedBackdrop = event.target === ref.current; }}
      onClick={(event) => { if (event.target === ref.current && ref.current.pressedBackdrop) close.current(); }}
    >
      <div className="dialog-head">
        {onBack && <button type="button" className="icon-btn dialog-back" aria-label="Back" title="Back" onClick={onBack}>{BACK}</button>}
        <div className="dialog-heading">
          <h2 id={headingId}>{title}</h2>
          {subtitle && <div className="dialog-sub">{subtitle}</div>}
        </div>
        <button type="button" className="icon-btn" aria-label="Close" title="Close" onClick={() => close.current()}>{CLOSE}</button>
      </div>
      {tabs && <div className="dialog-tabs">{tabs}</div>}
      <div className="dialog-body">{children}</div>
      {footer && <div className="dialog-foot">{footer}</div>}
    </dialog>
  );
}
