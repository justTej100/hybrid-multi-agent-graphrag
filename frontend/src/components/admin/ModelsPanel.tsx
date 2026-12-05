import { useEffect, useState } from 'react';
import { getAdminModels, type AdminModels } from '../../api';

const list = (models: string[]) => models.join(', then ') || '—';

function keyState(provider: AdminModels['providers'][number]): string {
  if (!provider.key_set) return 'No';
  const free = provider.free.filter(Boolean).length;
  const cost = free === provider.keys ? 'free' : free === 0 ? 'paid' : `${free} free, ${provider.keys - free} paid`;
  return provider.keys > 1 ? `Yes, ${provider.keys} keys (${cost})` : `Yes (${cost})`;
}

export default function ModelsPanel() {
  const [models, setModels] = useState<AdminModels | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    getAdminModels()
      .then(setModels)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load'));
  }, []);

  return (
    <div>
      <p className="page-sub">Which model each agent uses. This is set with environment variables on the server.</p>
      {error && <p className="login-error">{error}</p>}
      {models && (
        <>
          <div className="panel" style={{ marginBottom: '1rem' }}>
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>For you</th>
                  <th>For guests</th>
                </tr>
              </thead>
              <tbody>
                {models.agents.map((row) => (
                  <tr key={row.agent}>
                    <td>{row.agent}</td>
                    <td>{list(row.admin)}</td>
                    <td>{list(row.guests)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Provider</th>
                  <th>Model</th>
                  <th>Key set</th>
                </tr>
              </thead>
              <tbody>
                {models.providers.map((provider) => (
                  <tr key={provider.name}>
                    <td>{provider.name}</td>
                    <td>{provider.model}</td>
                    <td>{keyState(provider)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {!models && !error && <p className="loading">Loading…</p>}
    </div>
  );
}
