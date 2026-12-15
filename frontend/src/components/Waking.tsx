import { useEffect, useState } from 'react';

const SLOW_AFTER = 4000;

/** Shown while the first answer is awaited. Says why it is slow, because a sleeping server needs about a minute. */
export default function Waking() {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER);
    return () => clearTimeout(timer);
  }, []);

  return slow ? (
    <p className="waking" role="status">
      Waking up the server. After a quiet spell this can take about a minute.
    </p>
  ) : null;
}
