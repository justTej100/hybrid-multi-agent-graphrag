/**
 * Made-up sample data for the UI demo (docs/ui). Two invented biology
 * textbooks, a small concept graph, and canned tutor, quiz and flashcard
 * answers. None of it comes from a real book.
 */
import type { AdminModels, AdminStats, ConceptDetail, GraphEdge, GraphNode, StudySession } from '../api';
import type { Document, Figure, FlashcardOffer, Ingestion, MatchReport, MatchedExercise, MeResponse, Source } from '../types';

/** A finished book's progress, with changes for the ones that are not. */
export function ingestion(pages: number, changes: Partial<Ingestion> = {}): Ingestion {
  return {
    pages,
    skipped: 0,
    solutions: 0,
    embedded: pages,
    embed_left: 0,
    graph_built: pages,
    graph_left: 0,
    graph_not_built: 0,
    graph_free: 0,
    failed: 0,
    failed_pages: [],
    active: false,
    ...changes,
  };
}

export const BOOKS: Document[] = [
  {
    id: 'book-bio',
    title: 'Foundations of Biology',
    description: 'Cells, energy and inheritance, for a first-year course',
    status: 'ready',
    total_pages: 412,
    shared: true,
    flashcards_open: true,
    ingestion: ingestion(374, { skipped: 38 }),
    extraction: { pages_read: 212, pages_waiting: 0, pages_missed: 0, pages_plain: 3, figures: 188, bytes: 9_400_000 },
  },
  {
    id: 'book-plants',
    title: 'Plant Physiology Notes',
    description: 'How plants capture light, move water and grow',
    status: 'ready',
    total_pages: 168,
    shared: true,
    flashcards_open: false,
    exercises: { waiting: false, error: null, found: 6, matched: 4 },
    ingestion: ingestion(155, {
      skipped: 11,
      solutions: 2,
      graph_built: 154,
      failed: 1,
      failed_pages: [{ page_number: 73, step: 'graph', error: 'UnusableAnswer' }],
    }),
  },
  {
    id: 'book-genetics',
    title: 'Genetics Lecture Pack',
    description: 'Genes, inheritance and genomes',
    status: 'ready',
    total_pages: 96,
    shared: false,
    flashcards_open: false,
    ingestion: ingestion(90, { skipped: 6, graph_built: 48, graph_left: 42, active: true }),
  },
  {
    id: 'book-ecology',
    title: 'Field Ecology Handbook',
    description: 'Just uploaded',
    status: 'processing',
    total_pages: 512,
    shared: false,
    flashcards_open: false,
    ingestion: ingestion(474, { skipped: 38, embedded: 212, embed_left: 262, graph_built: 0, graph_left: 212, active: true }),
  },
];

const BOOK_TITLES: Record<string, string> = Object.fromEntries(BOOKS.map((book) => [book.id, book.title]));

export function bookTitle(id: string): string {
  return BOOK_TITLES[id] ?? 'Sample textbook';
}

export const OFFERS: FlashcardOffer[] = [
  {
    document_id: 'book-bio',
    title: 'Foundations of Biology',
    description: 'A few cards by email each week',
    subscribed: false,
    subscriber_count: 14,
  },
];

export const GUEST_ME: MeResponse = {
  email: 'guest@example.com',
  is_admin: false,
  chat: { cooldown_seconds: 300, daily_limit: 10, remaining_today: 7, retry_after_seconds: 0, unlimited: false },
  llm: { providers: ['gemini'], default: 'gemini' },
};

export const ADMIN_ME: MeResponse = {
  email: 'admin@example.com',
  is_admin: true,
  chat: { cooldown_seconds: 0, daily_limit: 0, remaining_today: null, retry_after_seconds: 0, unlimited: true },
  llm: { providers: ['gemini', 'deepseek'], default: 'gemini' },
};

type Concept = {
  key: string;
  name: string;
  type: string;
  mentions: number;
  book: string;
  page: number;
  description: string;
};

const CONCEPTS: Concept[] = [
  { key: 'photosynthesis', name: 'Photosynthesis', type: 'process', mentions: 46, book: 'book-bio', page: 112, description: 'How plants, algae and some bacteria turn light, water and carbon dioxide into sugar, releasing oxygen.' },
  { key: 'chloroplast', name: 'Chloroplast', type: 'organelle', mentions: 31, book: 'book-bio', page: 108, description: 'The organelle where photosynthesis happens, with stacked thylakoid membranes inside a fluid stroma.' },
  { key: 'light reactions', name: 'Light reactions', type: 'process', mentions: 24, book: 'book-plants', page: 41, description: 'The first stage of photosynthesis: light splits water and the energy is stored in ATP and NADPH.' },
  { key: 'calvin cycle', name: 'Calvin cycle', type: 'process', mentions: 22, book: 'book-plants', page: 47, description: 'The second stage: ATP and NADPH power the fixing of carbon dioxide into sugar.' },
  { key: 'atp', name: 'ATP', type: 'molecule', mentions: 58, book: 'book-bio', page: 88, description: 'The cell\'s short-term energy carrier, spent by almost every process that needs work done.' },
  { key: 'nadph', name: 'NADPH', type: 'molecule', mentions: 15, book: 'book-plants', page: 43, description: 'An electron carrier made in the light reactions and used to build sugar.' },
  { key: 'chlorophyll', name: 'Chlorophyll', type: 'molecule', mentions: 19, book: 'book-plants', page: 38, description: 'The green pigment that absorbs red and blue light.' },
  { key: 'thylakoid', name: 'Thylakoid', type: 'structure', mentions: 12, book: 'book-plants', page: 40, description: 'Membrane sacs in the chloroplast that hold chlorophyll and run the light reactions.' },
  { key: 'stroma', name: 'Stroma', type: 'structure', mentions: 9, book: 'book-plants', page: 46, description: 'The fluid around the thylakoids, where the Calvin cycle runs.' },
  { key: 'rubisco', name: 'Rubisco', type: 'enzyme', mentions: 11, book: 'book-plants', page: 48, description: 'The enzyme that attaches carbon dioxide to a sugar in the first step of the Calvin cycle.' },
  { key: 'carbon dioxide', name: 'Carbon dioxide', type: 'molecule', mentions: 27, book: 'book-bio', page: 113, description: 'The gas plants take in and fix into sugar.' },
  { key: 'oxygen', name: 'Oxygen', type: 'molecule', mentions: 33, book: 'book-bio', page: 114, description: 'Released when water is split in the light reactions; used up by cellular respiration.' },
  { key: 'glucose', name: 'Glucose', type: 'molecule', mentions: 40, book: 'book-bio', page: 92, description: 'A six-carbon sugar: built by photosynthesis, broken down by respiration.' },
  { key: 'stoma', name: 'Stomata', type: 'structure', mentions: 8, book: 'book-plants', page: 72, description: 'Pores in the leaf that let carbon dioxide in and water vapour out.' },
  { key: 'cellular respiration', name: 'Cellular respiration', type: 'process', mentions: 38, book: 'book-bio', page: 94, description: 'Breaking glucose down with oxygen to make ATP.' },
  { key: 'mitochondrion', name: 'Mitochondrion', type: 'organelle', mentions: 29, book: 'book-bio', page: 96, description: 'The organelle where most of the ATP from respiration is made.' },
  { key: 'glycolysis', name: 'Glycolysis', type: 'process', mentions: 17, book: 'book-bio', page: 95, description: 'The first step of respiration, splitting glucose in the cytoplasm.' },
  { key: 'krebs cycle', name: 'Krebs cycle', type: 'process', mentions: 14, book: 'book-bio', page: 99, description: 'A cycle in the mitochondrion that strips electrons from what is left of glucose.' },
  { key: 'electron transport chain', name: 'Electron transport chain', type: 'process', mentions: 16, book: 'book-bio', page: 101, description: 'A chain of membrane proteins that uses electrons to pump protons and make ATP.' },
  { key: 'enzyme', name: 'Enzyme', type: 'protein', mentions: 35, book: 'book-bio', page: 80, description: 'A protein that speeds up a reaction without being used up.' },
  { key: 'water', name: 'Water', type: 'molecule', mentions: 21, book: 'book-plants', page: 70, description: 'Split in the light reactions to supply electrons, releasing oxygen.' },
  { key: 'xylem', name: 'Xylem', type: 'tissue', mentions: 7, book: 'book-plants', page: 76, description: 'Tubes that carry water up from the roots to the leaves.' },
];

const LINKS: [string, string, string, string][] = [
  ['photosynthesis', 'OCCURS_IN', 'chloroplast', 'Photosynthesis takes place in the chloroplasts of leaf cells.'],
  ['photosynthesis', 'HAS_STAGE', 'light reactions', 'Photosynthesis has two stages, the first being the light reactions.'],
  ['photosynthesis', 'HAS_STAGE', 'calvin cycle', 'The second stage, the Calvin cycle, builds sugar.'],
  ['photosynthesis', 'PRODUCES', 'glucose', 'The overall product of photosynthesis is sugar such as glucose.'],
  ['photosynthesis', 'RELEASES', 'oxygen', 'Oxygen is given off as a by-product.'],
  ['photosynthesis', 'USES', 'carbon dioxide', 'Carbon dioxide from the air is the source of the carbon.'],
  ['light reactions', 'PRODUCES', 'atp', 'The light reactions store energy in ATP.'],
  ['light reactions', 'PRODUCES', 'nadph', 'They also make NADPH.'],
  ['light reactions', 'SPLITS', 'water', 'Light energy is used to split water molecules.'],
  ['light reactions', 'OCCURS_IN', 'thylakoid', 'The light reactions happen on the thylakoid membranes.'],
  ['chlorophyll', 'ABSORBS_LIGHT_FOR', 'light reactions', 'Chlorophyll captures the light that drives the reactions.'],
  ['chloroplast', 'CONTAINS', 'thylakoid', 'Inside each chloroplast are stacks of thylakoids.'],
  ['chloroplast', 'CONTAINS', 'stroma', 'The thylakoids sit in a fluid called the stroma.'],
  ['thylakoid', 'CONTAINS', 'chlorophyll', 'Chlorophyll is embedded in the thylakoid membrane.'],
  ['calvin cycle', 'OCCURS_IN', 'stroma', 'The Calvin cycle runs in the stroma.'],
  ['calvin cycle', 'USES', 'atp', 'Each turn of the cycle spends ATP.'],
  ['calvin cycle', 'USES', 'nadph', 'NADPH supplies the electrons to build sugar.'],
  ['calvin cycle', 'FIXES', 'carbon dioxide', 'Carbon dioxide is fixed into a three-carbon sugar.'],
  ['rubisco', 'CATALYSES', 'calvin cycle', 'Rubisco catalyses the first step of the Calvin cycle.'],
  ['rubisco', 'IS_A', 'enzyme', 'Rubisco is an enzyme.'],
  ['stoma', 'LETS_IN', 'carbon dioxide', 'Carbon dioxide enters the leaf through stomata.'],
  ['xylem', 'CARRIES', 'water', 'Xylem carries water up to the leaves.'],
  ['cellular respiration', 'BREAKS_DOWN', 'glucose', 'Respiration breaks glucose down.'],
  ['cellular respiration', 'USES', 'oxygen', 'Aerobic respiration needs oxygen.'],
  ['cellular respiration', 'PRODUCES', 'atp', 'Its purpose is to make ATP.'],
  ['cellular respiration', 'OCCURS_IN', 'mitochondrion', 'Most of respiration happens in the mitochondria.'],
  ['cellular respiration', 'HAS_STAGE', 'glycolysis', 'Respiration starts with glycolysis.'],
  ['cellular respiration', 'HAS_STAGE', 'krebs cycle', 'The Krebs cycle follows.'],
  ['cellular respiration', 'HAS_STAGE', 'electron transport chain', 'The electron transport chain makes most of the ATP.'],
  ['electron transport chain', 'PRODUCES', 'atp', 'Proton flow drives ATP synthase.'],
  ['glycolysis', 'BREAKS_DOWN', 'glucose', 'Glycolysis splits glucose into two pyruvate.'],
];

const byKey = new Map(CONCEPTS.map((concept) => [concept.key, concept]));

export const GRAPH_NODES: GraphNode[] = CONCEPTS.map((concept) => ({
  key: concept.key,
  name: concept.name,
  type: concept.type,
  description: concept.description,
  mention_count: concept.mentions,
  book_id: concept.book,
  page_number: concept.page,
}));

export const GRAPH_EDGES: GraphEdge[] = LINKS.map(([source, relationship, target, evidence]) => ({
  source_key: source,
  target_key: target,
  source: byKey.get(source)!.name,
  relationship,
  target: byKey.get(target)!.name,
  evidence,
  book_id: byKey.get(source)!.book,
  page_number: byKey.get(source)!.page,
}));

export function conceptDetail(key: string): ConceptDetail | null {
  const concept = byKey.get(key);
  if (!concept) return null;
  const links = LINKS.filter(([source, , target]) => source === key || target === key).map(
    ([source, relationship, target, evidence]) => {
      const out = source === key;
      const other = byKey.get(out ? target : source)!;
      return {
        key: other.key,
        name: other.name,
        relationship,
        direction: out ? ('out' as const) : ('in' as const),
        evidence,
        book_id: concept.book,
        page_number: concept.page,
      };
    },
  );
  const otherBook = concept.book === 'book-bio' ? 'book-plants' : 'book-bio';
  return {
    key,
    name: concept.name,
    type: concept.type,
    description: concept.description,
    books: [
      { id: concept.book, title: bookTitle(concept.book), can_open_pdf: true },
      ...(concept.mentions > 20 ? [{ id: otherBook, title: bookTitle(otherBook), can_open_pdf: true }] : []),
    ],
    mention_count: concept.mentions,
    excerpts: [
      {
        book_id: concept.book,
        book_title: bookTitle(concept.book),
        page_number: concept.page,
        text: `${concept.description} This section returns to ${concept.name.toLowerCase()} several times, so it is worth knowing well before the chapter test.`,
        can_open_pdf: true,
      },
      {
        book_id: concept.book,
        book_title: bookTitle(concept.book),
        page_number: concept.page + 3,
        text:
          key === 'light reactions'
            ? 'A worked example finds the light level that gives half the maximum, \\(P = \\tfrac{1}{2}P_{\\max}\\), for a sun leaf and a shade leaf.'
            : `A worked example shows ${concept.name.toLowerCase()} in a real leaf cell, followed by three review questions.`,
        can_open_pdf: true,
      },
    ],
    links,
    figures: key === 'light reactions' ? [LIGHT_CURVE] : [],
  };
}

/** The sample text shown on a page of a sample book in the demo's stand-in PDF viewer. */
export function pageText(bookId: string, page: number): string {
  const near = CONCEPTS.filter((concept) => concept.book === bookId).sort(
    (a, b) => Math.abs(a.page - page) - Math.abs(b.page - page),
  )[0];
  if (!near) return 'This book is still being processed.';
  return `${near.name}. ${near.description} The rest of this page goes into more detail, with a diagram and a short summary box.`;
}

function figure(id: string, kind: Figure['kind'], page: number, caption: string, width: number, height: number): Figure {
  return { id, kind, caption, page_number: page, document_id: 'book-plants', width, height };
}

/** Invented figures, drawn in demoFigureUrl.ts. */
const LIGHT_CURVE = figure('light-curve', 'figure', 41, 'Sugar made at rising light levels. The curve flattens near \\(P_{\\max}\\).', 360, 220);
const LEAF_TABLE = figure('leaf-table', 'table', 41, 'Sample sun and shade leaves compared', 360, 130);
const LOSS_EQUATION = figure('loss-equation', 'equation', 47, 'Equation 4.2, as printed', 300, 70);

export function source(bookId: string, page: number, text: string, figures?: Figure[]): Source {
  return {
    source_type: 'chunk',
    document_id: bookId,
    document_title: bookTitle(bookId),
    book_label: bookId === 'book-bio' ? 'b1' : 'b2',
    page_number: page,
    text,
    similarity: 0.82,
    figures,
  };
}

export const TUTOR_SOURCES: Source[] = [
  source('book-plants', 41, 'In the light reactions, energy absorbed by chlorophyll splits water and is stored in ATP and NADPH.', [LIGHT_CURVE, LEAF_TABLE]),
  source('book-bio', 112, 'Photosynthesis has two linked stages: the light reactions and the Calvin cycle.'),
  source('book-plants', 47, 'The Calvin cycle spends ATP and NADPH to fix carbon dioxide into sugar. What the leaf keeps is \\(N = S - rt\\).', [LOSS_EQUATION]),
];

/** Canned Socratic replies, used in order as the conversation goes on. */
export const TUTOR_REPLIES: string[] = [
  "Good place to start. Before I explain anything: a plant sitting in the sun takes in water and carbon dioxide and ends up with sugar. **Where do you think the energy to build that sugar comes from?** [b2 p41]\n\nHint: think about what the leaf is absorbing that a root is not.",
  "Yes, light. Now the harder part: light can't be stored in a jar, so the leaf has to turn it into something it can carry to where sugar is built. How much it makes depends on the light level \\(I\\) [b2 p41]:\n\n\\[ P = \\frac{P_{\\max}\\, I}{K + I} \\]\n\n| Leaf | \\(P_{\\max}\\) | \\(K\\) |\n|:--|--:|--:|\n| Sun | 24 | 300 |\n| Shade | 9 | 80 |\n\n**Can you name either of the two molecules the light reactions make for that?**",
  "That's right, ATP is one of them, and NADPH is the other. [b2 p41] Both are spent in the second stage, the **Calvin cycle**. [b2 p47]\n\nLast question for this round: **if a plant is moved into darkness, which stage stops first, and why does the other one stop soon after?**",
  "Exactly. The light reactions stop at once, and the Calvin cycle runs down a few seconds later once its ATP and NADPH are used up. [b1 p112] [b2 p47]\n\nYou've worked out the whole link between the two stages yourself. Want a short quiz on it?",
];

export const QUIZ = {
  questions: [
    {
      question: 'Where in the chloroplast do the light reactions take place?',
      citations: ['[b2 p40]'],
      choices: ['In the stroma', 'On the thylakoid membranes', 'In the outer membrane', 'In the cell wall'],
      correct_choice: 'On the thylakoid membranes',
    },
    {
      question: 'Which two molecules carry energy from the light reactions to the Calvin cycle?',
      citations: ['[b2 p41]'],
      choices: ['Glucose and oxygen', 'Water and carbon dioxide', 'ATP and NADPH', 'Chlorophyll and rubisco'],
      correct_choice: 'ATP and NADPH',
    },
    {
      question: 'What does rubisco do?',
      citations: ['[b2 p48]'],
      choices: [
        'Absorbs red and blue light',
        'Splits water into oxygen',
        'Attaches carbon dioxide to a sugar',
        'Pumps protons across a membrane',
      ],
      correct_choice: 'Attaches carbon dioxide to a sugar',
    },
    {
      question: 'A leaf makes \\(P = \\frac{P_{\\max} I}{K + I}\\) sugar. What is \\(P\\) when \\(I = K\\)?',
      citations: ['[b2 p41]'],
      choices: ['\\(0\\)', '\\(\\tfrac{1}{2} P_{\\max}\\)', '\\(P_{\\max}\\)', '\\(2K\\)'],
      correct_choice: '\\(\\tfrac{1}{2} P_{\\max}\\)',
    },
  ],
  sources: [
    source('book-plants', 40, 'Thylakoid membranes hold the chlorophyll and the proteins of the light reactions.'),
    source('book-plants', 41, 'ATP and NADPH made in the light reactions carry energy to the Calvin cycle.'),
    source('book-plants', 48, 'Rubisco joins carbon dioxide to a five-carbon sugar.'),
  ],
};

export const FLASHCARDS = {
  items: [
    { front: 'What are the two stages of photosynthesis?', back: 'The light reactions, then the Calvin cycle.', citations: ['[b1 p112]'] },
    { front: 'What gas is released when water is split?', back: 'Oxygen.', citations: ['[b1 p114]'] },
    { front: 'Where does the Calvin cycle run?', back: 'In the stroma of the chloroplast.', citations: ['[b2 p46]'] },
    { front: 'In \\(N = S - rt\\), what does \\(rt\\) stand for?', back: 'Sugar used up by respiration: the rate \\(r\\) times the time \\(t\\).', citations: ['[b2 p47]'] },
    { front: 'Why are leaves green?', back: 'Chlorophyll absorbs red and blue light and reflects green.', citations: ['[b2 p38]'] },
    { front: 'What lets carbon dioxide into a leaf?', back: 'Pores called stomata.', citations: ['[b2 p72]'] },
  ],
  sources: [
    source('book-bio', 112, 'Photosynthesis has two linked stages.'),
    source('book-bio', 114, 'Splitting water releases oxygen.'),
    source('book-plants', 46, 'The Calvin cycle runs in the stroma.'),
    source('book-plants', 47, 'What the leaf keeps is what it makes less what it burns.'),
    source('book-plants', 38, 'Chlorophyll absorbs mostly red and blue light.'),
    source('book-plants', 72, 'Stomata open to let carbon dioxide in.'),
  ],
};

/** The admin's last session, which the Learn tab reopens. */
export const LAST_SESSION: StudySession = {
  id: 'session-1',
  title: 'How do plants make sugar?',
  mode: 'tutor',
  updated_at: '2026-11-24T18:40:00Z',
  message_count: 4,
  scope: { type: 'library' },
  messages: [
    { id: 'm1', role: 'user', content: 'How do plants make sugar?' },
    { id: 'm2', role: 'assistant', content: TUTOR_REPLIES[0], sources: TUTOR_SOURCES },
    { id: 'm3', role: 'user', content: 'From sunlight?' },
    { id: 'm4', role: 'assistant', content: TUTOR_REPLIES[1], sources: TUTOR_SOURCES },
  ],
};

export const ADMIN_STATS: AdminStats = {
  document_count: 4,
  total_vectors: 2762,
  embedding: { model: '@cf/baai/bge-base-en-v1.5#cls', missing: 0, concepts_missing: 0, old_vectors: false },
  documents: [
    { id: 'book-bio', title: 'Foundations of Biology', status: 'ready', total_pages: 412, storage_path: 'documents/book-bio/book.pdf', chunk_count: 1310 },
    { id: 'book-plants', title: 'Plant Physiology Notes', status: 'ready', total_pages: 168, storage_path: 'documents/book-plants/book.pdf', chunk_count: 564 },
    { id: 'book-genetics', title: 'Genetics Lecture Pack', status: 'ready', total_pages: 96, storage_path: 'documents/book-genetics/book.pdf', chunk_count: 270 },
    { id: 'book-ecology', title: 'Field Ecology Handbook', status: 'processing', total_pages: 512, storage_path: 'documents/book-ecology/book.pdf', chunk_count: 618 },
  ],
};

const GEMINI = 'gemini: gemini-3.5-flash-lite';
const DEEPSEEK = 'deepseek: deepseek-flash';

export const ADMIN_MODELS: AdminModels = {
  providers: [
    { name: 'gemini', model: 'gemini-3.5-flash-lite', key_set: true, keys: 1, free: [true] },
    { name: 'deepseek', model: 'deepseek-flash', key_set: true, keys: 1, free: [false] },
  ],
  agents: [
    ...['refiner', 'query', 'response', 'eval', 'tutor'].map((agent) => ({ agent, admin: [DEEPSEEK], guests: [GEMINI] })),
    { agent: 'graph', admin: [DEEPSEEK], guests: [] },
  ],
};

const exercise = (
  chapter: number,
  number: number,
  page: number,
  question: string,
  solution: string | null,
  changes: Partial<MatchedExercise> = {},
): MatchedExercise => ({
  id: `exercise-${chapter}-${number}`,
  document_id: 'book-plants',
  chapter,
  number,
  question,
  page_number: page,
  held: false,
  locked: false,
  solution,
  solution_document_id: solution === null ? null : 'book-plants',
  solution_page: solution === null ? null : 158 + chapter,
  pointer: false,
  ...changes,
});

/** Invented exercises of an invented book. */
export const EXERCISES: MatchedExercise[] = [
  exercise(1, 1, 34, 'Why do most leaves look green?', 'Chlorophyll absorbs red and blue light and reflects much of the green light, which is what reaches your eye.'),
  exercise(1, 2, 34, 'A leaf is kept in green light only. What happens to its rate of photosynthesis, and why?', 'It drops sharply. Chlorophyll absorbs little green light, so less energy reaches the light reactions.'),
  exercise(1, 3, 35, 'Design an experiment that shows a plant releases oxygen.', null),
  exercise(2, 1, 67, 'Which two products of the light reactions does the Calvin cycle need?', 'ATP and NADPH.'),
  exercise(2, 2, 67, 'The Calvin cycle does not use light itself. Why does it still stop soon after dark in most plants?', 'It runs out of ATP and NADPH, which only the light reactions supply.'),
  exercise(2, 3, 68, 'Measure the oxygen given off by pondweed at three distances from a lamp.', 'See the lab booklet.', { pointer: true }),
];

export const MATCH_REPORT: Omit<MatchReport, 'exercises' | 'chapters'> = {
  waiting: false,
  error: null,
  warnings: [],
  duplicates: [],
  orphans: [[2, 7]],
  gaps: [],
  manuals: [],
};

export const EXERCISE_REPLY =
  'You are right that the light reactions matter here. Think about what they hand over to the next stage. What would the Calvin cycle run out of first once the light is gone?';
