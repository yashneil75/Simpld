import { useEffect, useRef } from 'react';

// True until the component unmounts: lets async actions that can't be aborted
// skip their state updates afterwards.
export function useMounted() {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return mounted;
}
