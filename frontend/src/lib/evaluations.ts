import type { EvaluationSectionMeta } from '../types';

/**
 * Maximum score per evaluation section. Mirrors EVALUATION_SECTION_MAX on the
 * Django side — the backend re-validates every write, these values drive the UI
 * only. Kept in one place so the rubric can be reused by reports/leaderboards.
 */
export const EVALUATION_SECTIONS: EvaluationSectionMeta[] = [
  { key: 'project', label: 'Project', max: 20, description: 'Overall quality and completeness of the delivered project.' },
  { key: 'attendance', label: 'Attendance', max: 10, description: 'Consistency of participation in scheduled sessions.' },
  { key: 'weekly_log', label: 'Weekly log', max: 10, description: 'Regularity and detail of the weekly progress logs.' },
  { key: 'git_commits', label: 'Git commits', max: 15, description: 'Frequency, granularity and discipline of version control usage.' },
  { key: 'contribution', label: 'Contribution', max: 15, description: 'Individual contribution of each team member.' },
  { key: 'milestones', label: 'Milestones completed', max: 15, description: 'On-time delivery of planned milestones.' },
  { key: 'objectives', label: 'Objectives fulfilled', max: 15, description: 'Degree to which the stated project objectives were met.' },
];

export const EVALUATION_TOTAL_MAX = EVALUATION_SECTIONS.reduce((sum, s) => sum + s.max, 0); // 100

export const EVALUATION_REMARK_MAX_LENGTH = 2000;
