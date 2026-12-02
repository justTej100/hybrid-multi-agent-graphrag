# pages

These are the screens `App.tsx` mounts: Home, Graph and Tutor for everyone, and Admin for the admin. They share `Layout` for the nav. Data comes from `api.ts`.

`HomePage.tsx` is `/` and is public. It says what Argus is, counts the ready books and mapped concepts, and links to the graph. A visitor sees the sign-in card (`components/SignInCard`, which also shows a failed sign-in's `?error=`) and the book titles. A signed-in person gets a question field that opens the Tutor with that question, and the book list from `components/admin/BookManager`: study a book, preview a PDF they may open, sign up for flashcards. The admin sees the same, plus a link to the Admin page.

`GraphPage.tsx` is `/graph` and is public. It fills the window under the nav and draws the most-mentioned concepts with `GraphCanvas`, with the search box, a hint line and the concept panel floating over it. A search box finds a concept. Clicking one opens a panel on the right (× or Escape closes it) with its description, books, short excerpts with page numbers, and connected concepts. Open page shows the PDF where the person may see it. A signed-in person can jump to the Tutor to learn that concept.

`TutorPage.tsx` is `/tutor` and needs a sign-in. Its tabs are Learn, Quiz and Flashcards, kept in `?tab=`. They live in `components/tutor`. `/study`, `/quiz` and `/flashcards` redirect to the matching tab, and `?q=` and `?document=` carry over.

`AdminPage.tsx` is `/admin`, for the admin only; anyone else is sent to Home. It shows `BookManager` with its admin controls (upload, delete, PDF sharing, flashcard signup) and the Database section (`components/admin/DatabasePanel`).

There is no login page. `/login` redirects to Home, keeping `?error=`.
