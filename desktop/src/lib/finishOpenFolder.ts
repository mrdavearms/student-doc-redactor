import { useState } from 'react';
import { api } from '../api';
import { friendlyError } from './errorMessage';

/** Opens a folder, keeping any refusal to show beside the button that was pressed. */
export function useOpenFolder() {
  const [problem, setProblem] = useState('');
  const open = async (folder: string) => {
    setProblem('');
    try {
      await api.openFolder(folder);
    } catch (e) {
      setProblem(friendlyError(e));
    }
  };
  return { open, problem };
}
