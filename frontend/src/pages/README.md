# pages

These are the three screens, plus sign-in, that `App.tsx` mounts. They share `Layout` for the nav. Data comes from `api.ts`.

`HomePage.tsx` is `/` and is public. It says what Argus is, counts the ready books and mapped concepts, and links to the graph. A visitor sees the book list and a Sign in button. A signed-in person gets a question field that opens the Tutor with that question, and the book list from `components/admin/BookManager`: study a book, preview a shared PDF, sign up for flashcards. The admin sees the same component with upload, delete, sharing and flashcard-signup controls, and a collapsed Database section (`components/admin/DatabasePanel`).

`GraphPage.tsx` is `/graph` and is public. It draws the most-mentioned concepts with `GraphCanvas`. A search box finds a concept. Clicking one shows its description, books, short excerpts with page numbers, and connected concepts. Open page shows the PDF where the person may see it. A signed-in person can jump to the Tutor to learn that concept.

`TutorPage.tsx` is `/tutor` and needs a sign-in. Its tabs are Learn, Quiz and Flashcards, kept in `?tab=`. They live in `components/tutor`. `/study`, `/quiz` and `/flashcards` redirect to the matching tab, and `?q=` and `?document=` carry over.

`LoginPage.tsx` is `/login`. It starts Google sign-in and shows error messages from the query string when OAuth fails.
