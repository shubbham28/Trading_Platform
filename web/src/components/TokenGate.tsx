import { useEffect, useState, ReactNode } from 'react';
import {
  Box,
  Button,
  Container,
  Paper,
  TextField,
  Typography,
  Alert,
} from '@mui/material';
import LockIcon from '@mui/icons-material/Lock';
import { getToken, setToken } from '../utils/auth';

/**
 * Sign-in for a single operator.
 *
 * Not a login form: there are no accounts. It collects the one shared token the
 * server checks, and exists because this UI can approve an order that reaches a
 * real venue, so it should not be usable by whoever opens the page.
 *
 * It cannot verify the token by itself -- only the server can -- so a wrong one
 * is reported by the first 401, which clears it and brings this screen back.
 */
export default function TokenGate({ children }: { children: ReactNode }) {
  const [token, setLocal] = useState(getToken());
  const [draft, setDraft] = useState('');
  const [rejected, setRejected] = useState(false);

  useEffect(() => {
    // The api client fires this when a request comes back 401.
    const onAuthRequired = () => {
      setLocal('');
      setRejected(true);
    };
    window.addEventListener('auth-required', onAuthRequired);
    return () => window.removeEventListener('auth-required', onAuthRequired);
  }, []);

  if (token) return <>{children}</>;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed) return;
    setToken(trimmed);
    setLocal(trimmed);
    setRejected(false);
    setDraft('');
  };

  return (
    <Container maxWidth="sm" sx={{ mt: 10 }}>
      <Paper sx={{ p: 4 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
          <LockIcon sx={{ mr: 1 }} />
          <Typography variant="h6">Trading Platform</Typography>
        </Box>

        {rejected && (
          <Alert severity="error" sx={{ mb: 2 }}>
            That token was refused. Check <code>AUTH_TOKEN</code> on the server.
          </Alert>
        )}

        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Enter the access token. It is the server's <code>AUTH_TOKEN</code>, and
          it is kept only until this tab closes.
        </Typography>

        <form onSubmit={submit}>
          <TextField
            fullWidth
            autoFocus
            type="password"
            label="Access token"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            sx={{ mb: 2 }}
          />
          <Button type="submit" variant="contained" fullWidth disabled={!draft.trim()}>
            Continue
          </Button>
        </form>
      </Paper>
    </Container>
  );
}
