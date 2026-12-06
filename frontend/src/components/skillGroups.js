/* Skills that came together (the backend's `group`: the source they were
 * installed from, or the package a linked skill lives in), so the Skills page
 * and the Tools menu can turn them on and off together. A "group" of one is
 * just a skill, so it is listed with the rest. */

export function groupSkills(skills) {
  const byKey = new Map();
  for (const skill of skills) {
    if (!skill.group) continue;
    if (!byKey.has(skill.group)) byKey.set(skill.group, []);
    byKey.get(skill.group).push(skill);
  }
  const groups = [...byKey.entries()]
    .filter(([, members]) => members.length > 1)
    .map(([key, members]) => ({ key, label: groupLabel(key), from: groupFrom(key), skills: members }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const grouped = new Set(groups.flatMap((group) => group.skills.map((skill) => skill.id)));
  return { groups, loose: skills.filter((skill) => !grouped.has(skill.id)) };
}

// "supabase/agent-skills" reads as "supabase"; "understand-anything-plugin" as "understand-anything".
export function groupLabel(key) {
  const [owner, repo] = key.split('/');
  if (repo && /^(agent-)?skills$/i.test(repo)) return owner;
  return (repo ?? key).replace(/[-_](plugin|skills)$/i, '');
}

const groupFrom = (key) => (key.includes('/') ? key : null);

// Skills a group switch acts on: those that can be used at all.
export const switchable = (group) => group.skills.filter((skill) => !skill.problem);

// 'on', 'off' or 'mixed', for a group's switch.
export function groupState(group) {
  const members = switchable(group);
  const on = members.filter((skill) => skill.enabled).length;
  return on === 0 ? 'off' : on === members.length ? 'on' : 'mixed';
}
