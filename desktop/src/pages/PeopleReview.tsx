import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check } from 'lucide-react';
import { useStore } from '../store';
import { api } from '../api';
import { useStillHere } from '../hooks/useStillHere';
import { friendlyError } from '../lib/errorMessage';
import type { PersonInfo } from '../types';
import { effectiveRoleMap } from '../lib/peopleRoles';
import { MAX_ROLE_LENGTH, roleRefusal } from '../lib/reviewPeople';
import { Alert, Badge, Button, Card, Field, LiveRegion, PageHeader, Progress, TextInput } from '../components/ui';
import { SelectInput } from '../components/review/SelectInput';

const IGNORE = '__ignore__';
const CUSTOM = '__custom__';

export default function PeopleReview() {
  const {
    detectionResults, userSelections, folderPath, studentName,
    parentNames, familyNames, organisationNames, redactHeaderFooter,
    personRoles, personCustomLabels, ignoredPeople, inputMode, workflowMode,
    navigateTo, setPersonRole, setPersonIgnored,
    acceptSuggestedRoles, peopleAutoSkippedKey, setPeopleAutoSkippedKey,
  } = useStore();

  const stillHere = useStillHere();
  const isPaste = inputMode === 'paste';
  const fetchPeople = isPaste ? api.textPeople : api.deidentifyPeople;
  const fetchLabels = isPaste ? api.textLabels : api.deidentifyLabels;

  const [people, setPeople] = useState<PersonInfo[] | null>(null);
  const [roleOptions, setRoleOptions] = useState<{ key: string; label: string }[]>([]);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  // Why the people could not be loaded. Kept SEPARATE from `people`: an
  // error used to leave `people` as [], which the zero-people auto-skip below
  // read as "nobody to classify" and navigated on — wiping the error message
  // with it. The user reached Final Confirmation having classified no one,
  // every person became [Other person], and Back could not return here.
  const [loadFailed, setLoadFailed] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [customOpen, setCustomOpen] = useState<Record<string, boolean>>({});
  // The typed roles the current `labels` were worked out from. A refusal is
  // only shown when they still match what is typed, never against old labels.
  const [labelsFor, setLabelsFor] = useState<Record<string, string>>({});
  const [checking, setChecking] = useState(false);
  // Why a typed role could not be checked. Moving on would let a role the
  // engine refuses turn into "Other person" without anyone being told.
  const [checkFailed, setCheckFailed] = useState<string | null>(null);
  const skipKey = useRef('');

  const requestBody = useCallback(() => {
    const selectedKeys: string[] = [];
    for (const doc of detectionResults?.documents ?? []) {
      doc.matches.forEach((_, idx) => {
        const key = `${doc.path}_${idx}`;
        if (userSelections[key]) selectedKeys.push(key);
      });
    }
    const split = (s: string) => s.split(',').map((n) => n.trim()).filter(Boolean);
    const body: Record<string, unknown> = {
      mode: workflowMode,
      folder_path: folderPath,
      student_name: studentName,
      parent_names: split(parentNames),
      family_names: split(familyNames),
      organisation_names: split(organisationNames),
      redact_header_footer: redactHeaderFooter,
      documents: (detectionResults?.documents ?? []).map((d) => d.path),
      selected_keys: selectedKeys,
      folder_action: null,
      // The preview must show what a run would produce, and a run uses the
      // DISPLAYED values (suggestions included) — see effectiveRoleMap.
      person_roles: people
        ? effectiveRoleMap(people, personRoles, ignoredPeople)
        : personRoles,
      person_custom_labels: personCustomLabels,
      ignored_people: ignoredPeople,
    };
    // The paste endpoints build folder_path/documents/folder_action/
    // custom_output_* themselves — a paste has none of those, and the
    // renderer must never fabricate one.
    if (isPaste) {
      delete body.folder_path;
      delete body.documents;
      delete body.folder_action;
      delete body.custom_output_path;
      delete body.custom_output_filename;
    }
    return body;
  }, [detectionResults, userSelections, folderPath, studentName, parentNames,
      familyNames, organisationNames, redactHeaderFooter, personRoles,
      personCustomLabels, ignoredPeople, people, isPaste, workflowMode]);

  // Load the people on mount (and again on "Try again").
  useEffect(() => {
    let cancelled = false;
    fetchPeople(requestBody())
      .then((res) => {
        // This screen can still be fading out: an empty answer then would
        // move the user on from wherever they went.
        if (cancelled || !stillHere()) return;
        setPeople(res.people);
        setRoleOptions(res.roles);
        setLabels(Object.fromEntries(res.people.map((p) => [p.full_name, p.label])));
      })
      .catch((e) => {
        if (cancelled || !stillHere()) return;
        // The backend cache may be gone — force a fresh detection next time,
        // or the wizard loops with no way forward (CLAUDE.md rule 41).
        if (/no cached detection data/i.test((e as Error)?.message ?? '')) {
          useStore.getState().setDetectionParamsKey('');
        }
        setLoadFailed(friendlyError(e));
      })
      .finally(() => { if (!cancelled && stillHere()) setLoading(false); });
    return () => { cancelled = true; };
  }, [attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  // Labels are recomputed by the backend on every change: reassigning one
  // person can renumber every other person sharing that role, so the whole set
  // has to come back, and the numbering rules must live in exactly one place.
  useEffect(() => {
    if (!people || people.length === 0) return;
    let cancelled = false;
    fetchLabels(requestBody())
      .then((res) => {
        if (cancelled) return;
        setLabels(res.labels);
        setLabelsFor(personCustomLabels);
      })
      .catch(() => { /* preview only — the run itself is authoritative */ });
    return () => { cancelled = true; };
  }, [personRoles, personCustomLabels, ignoredPeople, people, requestBody, fetchLabels]);

  const needsInput = useMemo(
    () => (people ?? []).filter(
      (p) => p.confidence === 'unknown' && !personRoles[p.full_name]
             && !ignoredPeople.includes(p.full_name),
    ).length,
    [people, personRoles, ignoredPeople],
  );

  // Unknowns first: the ones needing attention lead. The order is fixed once
  // the list loads. Re-sorting on each answer moved the row being answered, and
  // moving a focused control in the page drops keyboard focus.
  const ordered = useMemo(
    () => [...(people ?? [])].sort((a, b) =>
      Number(b.confidence === 'unknown') - Number(a.confidence === 'unknown')),
    [people],
  );

  // Nobody to classify: skip straight on, guarded so Back doesn't bounce
  // the user forward again (same pattern as ConversionStatus, rule 38).
  useEffect(() => {
    if (loading || people === null || people.length > 0) return;
    const key = `people:${folderPath}:${studentName}`;
    if (peopleAutoSkippedKey === key || skipKey.current === key) return;
    skipKey.current = key;
    setPeopleAutoSkippedKey(key);
    navigateTo('final_confirmation');
  }, [loading, people, folderPath, studentName, peopleAutoSkippedKey,
      setPeopleAutoSkippedKey, navigateTo]);

  if (!detectionResults) return null;

  if (loading) {
    return (
      <div>
        <PageHeader title="Who’s who?" />
        <Progress label="Working out who is who in your documents" />
      </div>
    );
  }

  if (loadFailed !== null) {
    return (
      <div className="space-y-4">
        <PageHeader title="Who’s who?" />
        <Alert tone="danger" title="The list of people could not be loaded">
          <p>{loadFailed}</p>
        </Alert>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => navigateTo('document_review')}>
            <ArrowLeft size={16} aria-hidden="true" /> Back
          </Button>
          <Button onClick={() => { setLoading(true); setLoadFailed(null); setAttempt((a) => a + 1); }}>
            Try again
          </Button>
        </div>
      </div>
    );
  }

  if (people !== null && people.length === 0) {
    return (
      <div>
        <PageHeader
          title="Who’s who?"
          lead="Apart from the student, there are no people to describe."
        />
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => navigateTo('document_review')}>
            <ArrowLeft size={16} aria-hidden="true" /> Back
          </Button>
          <Button onClick={() => navigateTo('final_confirmation')}>
            Continue to summary <ArrowRight size={16} aria-hidden="true" />
          </Button>
        </div>
      </div>
    );
  }

  const currentValue = (p: PersonInfo) => {
    if (ignoredPeople.includes(p.full_name)) return IGNORE;
    if (personCustomLabels[p.full_name] || customOpen[p.full_name]) return CUSTOM;
    return personRoles[p.full_name] || p.suggested_role;
  };

  const reason = (p: PersonInfo) => {
    if (p.source === 'entered') return 'You entered this name yourself.';
    if (p.confidence === 'unknown') return 'There was not enough around this name to tell. Please choose.';
    const what = roleOptions.find((r) => r.key === p.suggested_role)?.label
      ?? p.suggested_role;
    return `Looks like: ${what.toLowerCase()}, because “${p.evidence}” appears nearby.`;
  };

  const refusal = (p: PersonInfo): string | null => {
    const typed = personCustomLabels[p.full_name];
    if (!typed || labelsFor[p.full_name] !== typed || ignoredPeople.includes(p.full_name)) return null;
    return roleRefusal(typed, labels[p.full_name]);
  };

  const commitCustomRole = (p: PersonInfo, typed: string) =>
    setPersonRole(p.full_name, personRoles[p.full_name] || 'other', typed.trim());

  const inputId = (p: PersonInfo) => `custom-role-${(people ?? []).indexOf(p)}`;

  const handleContinue = async () => {
    // Leaving the box and pressing Continue happen together, so a role typed a
    // moment ago may not have been checked. Ask now: moving on would turn a
    // refused role into "Other person" without the teacher ever seeing it.
    // Leaving the box normally saves it, but assistive technology can press
    // Continue without leaving it, so save what each open box holds first.
    for (const p of ordered) {
      const box = document.getElementById(inputId(p));
      if (box instanceof HTMLInputElement && box.value.trim() !== (personCustomLabels[p.full_name] ?? '')) {
        commitCustomRole(p, box.value);
      }
    }
    const { personCustomLabels: custom, personRoles: chosen } = useStore.getState();
    const typed = ordered.filter((p) => custom[p.full_name] && !ignoredPeople.includes(p.full_name));
    if (typed.length > 0) {
      setChecking(true);
      try {
        const res = await fetchLabels({
          ...requestBody(),
          person_roles: effectiveRoleMap(people ?? [], chosen, ignoredPeople),
          person_custom_labels: custom,
        });
        setCheckFailed(null);
        setLabels(res.labels);
        setLabelsFor(custom);
        const refused = typed.find((p) => roleRefusal(custom[p.full_name], res.labels[p.full_name]));
        if (refused) {
          document.getElementById(inputId(refused))?.focus();
          return;
        }
      } catch (e) {
        if (!stillHere()) return;
        if (/no cached detection data/i.test((e as Error)?.message ?? '')) {
          useStore.getState().setDetectionParamsKey('');
        }
        setCheckFailed(friendlyError(e));
        return;
      } finally {
        setChecking(false);
      }
      if (!stillHere()) return;
    }
    // What the lists SHOW is what the run uses, so commit it.
    acceptSuggestedRoles(effectiveRoleMap(people ?? [], chosen, ignoredPeople));
    navigateTo('final_confirmation');
  };

  const status = needsInput > 0
    ? `${needsInput} of ${people?.length} still need you to choose.`
    : 'Everyone has a role.';

  return (
    <div>
      <PageHeader
        title="Who’s who?"
        lead="Choose a role for each person. The role becomes the label that replaces their name."
      />

      <div className="space-y-5 [&_input]:scroll-mb-28 [&_select]:scroll-mb-28">
        <Alert tone="info" role="note" title="About the labels">
          <ul className="mt-1 list-disc space-y-1 pl-4">
            <li>The app’s own labels never contain any part of a name, not even initials.</li>
            <li>
              A role you type is checked, and refused if it contains a name the app knows. The app
              cannot recognise every name, so never type a name or initials in a role.
            </li>
            <li>
              Knowing that someone is a teacher rather than a paediatrician helps an AI tool
              read their comments properly.
            </li>
            <li>
              A very specific role can point to one person. If you are unsure, use a general one
              or leave it as Other person.
            </li>
          </ul>
        </Alert>

        <ul aria-label="People found" className="space-y-3">
          {ordered.map((p) => {
            const value = currentValue(p);
            const ignored = ignoredPeople.includes(p.full_name);
            const answered = ignored || Boolean(personRoles[p.full_name]);
            const refused = refusal(p);

            return (
              <li key={p.full_name}>
                <Card className="p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="break-words text-base font-semibold text-ink">{p.full_name}</h2>
                    <span className="text-sm text-muted">
                      {p.occurrences} mention{p.occurrences === 1 ? '' : 's'}
                    </span>
                    {answered
                      ? <Badge tone="info" icon={<Check size={12} />}>Chosen by you</Badge>
                      : p.confidence === 'unknown' && <Badge tone="warning">Please choose</Badge>}
                  </div>
                  <p className="mt-1 text-sm text-muted">{reason(p)}</p>
                  {p.snippet && (
                    <p className="mt-1.5 break-words border-l-2 border-line pl-3 text-sm text-ink">
                      {p.snippet.length > 140 ? `${p.snippet.slice(0, 140)}…` : p.snippet}
                    </p>
                  )}

                  <div className="mt-3 flex flex-wrap items-start gap-3">
                    <Field
                      label={<>Role <span className="sr-only">of {p.full_name}</span></>}
                      className="w-60"
                    >
                      <SelectInput
                        value={value}
                        onChange={(e) => {
                          const v = e.target.value;
                          setCheckFailed(null);
                          if (v === IGNORE) {
                            setPersonIgnored(p.full_name, true);
                            setCustomOpen({ ...customOpen, [p.full_name]: false });
                          } else if (v === CUSTOM) {
                            setPersonIgnored(p.full_name, false);
                            setCustomOpen({ ...customOpen, [p.full_name]: true });
                          } else {
                            setCustomOpen({ ...customOpen, [p.full_name]: false });
                            setPersonRole(p.full_name, v);
                          }
                        }}
                      >
                        {roleOptions.map((r) => (
                          <option key={r.key} value={r.key}>{r.label}</option>
                        ))}
                        <option value={CUSTOM}>Something else…</option>
                        <option value={IGNORE}>Not a person, ignore</option>
                      </SelectInput>
                    </Field>

                    {value === CUSTOM && (
                      <Field
                        id={inputId(p)}
                        label={<>Role in your words <span className="sr-only">for {p.full_name}</span></>}
                        error={refused}
                        className="min-w-0 flex-1 basis-60"
                      >
                        <TextInput
                          placeholder="For example, Speech pathologist"
                          defaultValue={personCustomLabels[p.full_name] ?? ''}
                          maxLength={MAX_ROLE_LENGTH}
                          onChange={() => setCheckFailed(null)}
                          onKeyDown={(e) => { if (e.key === 'Enter') commitCustomRole(p, e.currentTarget.value); }}
                          onBlur={(e) => commitCustomRole(p, e.target.value)}
                        />
                      </Field>
                    )}
                  </div>

                  <p className="mt-3 text-sm text-ink">
                    {ignored ? 'Not treated as a person’s name.' : (
                      <>
                        Will appear as{' '}
                        <span className="rounded-control border border-line bg-paper px-1.5 py-0.5 font-mono">
                          {labels[p.full_name] ?? p.label}
                        </span>
                      </>
                    )}
                  </p>
                </Card>
              </li>
            );
          })}
        </ul>
      </div>

      <LiveRegion message={status} />
      <div className="sticky bottom-0 z-10 -mx-4 mt-5 flex flex-wrap items-center justify-between gap-3 rounded-t-card border border-line bg-surface px-4 py-3">
        {checkFailed !== null && (
          <Alert tone="danger" className="basis-full" title="The role you typed could not be checked">
            <p>{checkFailed} You can try again, or choose a role from the list instead.</p>
            <Button variant="secondary" size="sm" className="mt-2" loading={checking} onClick={handleContinue}>
              Check again
            </Button>
          </Alert>
        )}
        <p aria-hidden="true" className="min-w-0 flex-1 basis-48 text-sm font-semibold text-ink">{status}</p>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => navigateTo('document_review')}>
            <ArrowLeft size={16} aria-hidden="true" /> Back
          </Button>
          <Button loading={checking} onClick={handleContinue}>
            Continue to summary <ArrowRight size={16} aria-hidden="true" />
          </Button>
        </div>
      </div>
    </div>
  );
}
