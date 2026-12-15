import { useSearchParams } from 'react-router-dom';
import FlashcardsTab from '../components/tutor/FlashcardsTab';
import LearnTab from '../components/tutor/LearnTab';
import PracticeTab from '../components/tutor/PracticeTab';
import QuizTab from '../components/tutor/QuizTab';
import PageHead from '../components/PageHead';
import BookManager from '../components/admin/BookManager';

const TABS = [
  { id: 'learn', label: 'Learn', hint: 'The tutor asks and hints instead of handing you the answer' },
  { id: 'practice', label: 'Practice', hint: 'Exercises printed in the books. The solution stays hidden until you ask for it' },
  { id: 'quiz', label: 'Quiz', hint: 'Multiple-choice questions written from the books' },
  { id: 'flashcards', label: 'Flashcards', hint: 'Cards to flip, with the page behind each one' },
  { id: 'books', label: 'Books', hint: 'Study a book, preview its PDF, or get flashcards by email' },
] as const;

type TabId = (typeof TABS)[number]['id'];

function isTab(value: string | null): value is TabId {
  return TABS.some((tab) => tab.id === value);
}

/** The tutor: one page with a tab for each way of studying. The tab is kept in the URL. */
export default function TutorPage() {
  const [params, setParams] = useSearchParams();
  const requested = params.get('tab');
  const tab: TabId = isTab(requested) ? requested : 'learn';
  const index = TABS.findIndex((item) => item.id === tab);
  const current = TABS[index];

  function choose(id: TabId) {
    // Changing tab drops the one-off ?q= and ?document= so the Learn tab does not ask again.
    setParams(id === 'learn' ? {} : { tab: id });
  }

  return (
    <div>
      <PageHead chapter={`Chapter ${index + 1}`} title={current.label} />
      <div className="tutor-tabs" role="tablist" aria-label="Study mode">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={item.id === tab}
            className={item.id === tab ? 'tutor-tab active' : 'tutor-tab'}
            onClick={() => choose(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <p className="tutor-tab-hint">{current.hint}.</p>
      <div role="tabpanel">
        {tab === 'learn' && <LearnTab key={params.get('exercise') ?? ''} />}
        {tab === 'practice' && <PracticeTab />}
        {tab === 'quiz' && <QuizTab />}
        {tab === 'flashcards' && <FlashcardsTab />}
        {tab === 'books' && <BookManager />}
      </div>
    </div>
  );
}
