# components

Pieces the pages are built from. They do not own routes.

`Layout.tsx` wraps every screen. It loads the current user and draws the menu on the left: the site's name, the pages (Home and Graph for everyone, Tutor once signed in, Admin for the admin), the books from `Contents.tsx`, the switch for the night colours, the link to the source, and *Sign in with Google*, or the signed-in email (admin) or a rate-limit label (guest) with Logout. With `full` the page fills the window beside the menu, which the Graph uses. `PageHead.tsx` draws the chapter line and title at the top of a page.

`ProtectedRoute.tsx` calls the session check before rendering the Tutor or a book page. A missing session sends the person to Home, where they can sign in and are then brought back. If the check itself fails, it offers *Try again*.

`GraphCanvas.tsx` draws the knowledge graph as SVG with a small force layout written here, so no chart library is needed. Bigger circles are mentioned on more pages. It fills its box, and handles zoom (wheel, the +, − and reset buttons with their hover hints, and the +, - and 0 keys), pan, hover, selection, search highlights and keyboard focus.

`PdfViewer.tsx` fetches the PDF bytes for a document id with the session cookie and renders them with `react-pdf`. The `page` prop scrolls the viewer to that page. That is how a citation becomes a visible textbook page. The pages use it through `PdfPane.tsx`, which loads the viewer and `react-pdf` the first time a PDF is shown.

`AnswerBlock.tsx` renders answer markdown, with a button below it for each page it cites and a warning if a citation is wrong. A click tells the parent which document and page to open.

`ConfirmDeleteModal.tsx` asks before the book manager deletes one textbook or many.

`tutor/` holds the Tutor page's tabs. `LearnTab` is the chat: whole library or one book, the Socratic tutor switch (on by default), retrieval mode, and the model picker when the person has more than one model. The answer is on the left and the cited page on the right. An admin's thread is saved and reloaded. `QuizTab` writes multiple-choice questions and marks a pick. `FlashcardsTab` makes cards to flip, emails them, and lets the admin send them to subscribers.

`MenuIcons.tsx` holds the Google, GitHub and colour switch icons of the menu.

`admin/` holds the book tools. `BookManager` lists books for anyone signed in (the Tutor page's Books tab); with `manage` it adds `UploadPanel`, the page chooser, `IngestionStatus` (progress, failed pages, retry), delete, PDF sharing and flashcard signup, which the Admin page uses. `DatabasePanel` shows vector counts, sample chunks and Supabase links, on the Admin page.
