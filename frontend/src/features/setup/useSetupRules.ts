'use client';

// The rules of one workspace (GET /setup/{case}/rules), and the role names that turn the keys in `roles` into words. The role names are
// optional: a key with no match shows as returned.
import { useEffect, useState } from 'react';

import { readPrimaryRoles, readRules } from './api';
import { useRead } from './read';

export function useSetupRules(caseId: string) {
  const rules = useRead(() => readRules(caseId));
  const [names, setNames] = useState<Map<string, string>>(() => new Map());
  useEffect(() => {
    let live = true;
    readPrimaryRoles()
      .then((read) => live && setNames(new Map(read.roles.map((role) => [role.key, role.name]))))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  return { ...rules, names };
}
