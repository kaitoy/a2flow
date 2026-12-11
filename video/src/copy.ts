/** Caption text for each locale of the promo video. */

/** A locale the promo is rendered in. */
export type Locale = 'en' | 'ja';

/** Every caption one rendering of the promo shows, keyed by where it appears. */
export type Copy = {
  /** Headline of the opening scene; reuses the landing page's `home.hero.title`. */
  hook: string;
  /** The part of `hook` drawn in the accent color; must occur in `hook`. */
  hookAccent: string;
  /** Caption over the workflow-design screenshots; this and the next two break their two lines at `\n`. */
  design: string;
  /** Caption over the workflow-session screenshot. */
  run: string;
  /** Caption over the approval-request screenshot. */
  approve: string;
  /** Call to action above the demo URL. */
  ctaTagline: string;
  /** Small print under the demo URL. */
  ctaNote: string;
};

/** Captions per locale. */
export const COPY: Record<Locale, Copy> = {
  en: {
    hook: 'The workflow engine is now an agent.',
    hookAccent: 'an agent',
    design: 'Describe the procedure.\nThe agent plans the tasks.',
    run: 'Run it in chat.\nThe agent asks with forms.',
    approve: 'Approvals that carry\nreal authority.',
    ctaTagline: 'Try the live demo',
    ctaNote: 'Free · resets daily · bring your own LLM key',
  },
  ja: {
    hook: 'ワークフローエンジンは、いまやエージェント。',
    hookAccent: 'エージェント',
    design: '手順を伝えると、\nエージェントがタスクに分ける。',
    run: '実行はチャットで。\n必要な値はエージェントがフォームで聞いてくる。',
    approve: '承認されるまで、\nそのツールは呼べない。',
    ctaTagline: '公開デモで試せます',
    ctaNote: '無料、データは毎日リセット。LLM の API キーは各自で',
  },
};

/** The public demo the video sends viewers to. */
export const CTA_URL = 'a2flow-demo.kaitoy.xyz';
