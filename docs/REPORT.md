# DM Manager: A Team Inbox for High-Volume Instagram Business Messages

## Title page

**A Project Report submitted in partial fulfilment of the requirements for the award of the degree of \[Degree, e.g. Bachelor of Technology / MCA\] in \[Branch\]**

|  |  |
| --- | --- |
| Project | DM Manager: A Team Inbox for High-Volume Instagram Business Messages |
| Submitted by | Deepanshi Agarwal |
| University roll number | \[Roll number\] |
| Under the guidance of | \[Supervisor name, designation\] |
| Department | \[Department name\] |
| Institution | Graphic Era \[Deemed to be University / Hill University\], Dehradun |
| Session | \[Academic session, e.g. 2025–2026\] |
| Live demo | https://dm-manager-pfwi.onrender.com (dashboard at /app) |
| Source code | https://github.com/deepanshi-code/DM\_Manager |

Items in square brackets are placeholders to fill in before submission.

## Declaration

I hereby declare that the work presented in this report, titled "DM Manager: A Team Inbox for High-Volume Instagram Business Messages", submitted to \[Department\], Graphic Era \[University\], is a record of the project work carried out by me under the guidance of \[Supervisor name\]. This work has not been submitted elsewhere for the award of any degree. Sources and tools used are acknowledged in this report.

Deepanshi Agarwal · Roll number: \[Roll number\] · Date: \[Date\] · Signature: \_\_\_\_\_\_\_\_\_\_\_\_

## Certificate

This is to certify that the project report titled "DM Manager: A Team Inbox for High-Volume Instagram Business Messages", submitted by Deepanshi Agarwal (\[Roll number\]), is a record of work carried out under my supervision and is approved for submission.

&#91;Supervisor name\], \[Designation\], \[Department\] · Signature: \_\_\_\_\_\_\_\_\_\_\_\_ · Date: \[Date\]

## Acknowledgement

I thank \[Supervisor name\] for guidance throughout this project, and \[Head of Department\] and the faculty of \[Department\] for their support. I also thank the co-founder of a small Instagram-based business who described the problem of unanswered customer messages that motivated this work; no data from that business was used.

Use of tools: \[State here any software tools and AI assistants used during the project and for what, as required by the university's academic-integrity policy.\]

## Abstract

The problem addressed is that of small businesses that sell through Instagram and receive 500 or more direct messages (DMs) a day. The native Instagram inbox lists conversations by most recent message, so older unanswered customers move out of view. Some customers never get a reply, some get one late, and follow-ups are forgotten. This project, DM Manager, is a web application that aims to make sure no customer conversation can be lost.

The system has an Express API \[10\], a PostgreSQL database \[7\] (PGlite \[8\] in development) and a React dashboard \[9\]. It receives Instagram webhook events \[6\], stores each message exactly once and tracks every conversation through the states NEW, OPEN, WAITING\_ON\_CUSTOMER and RESOLVED. "Overdue" is a separate timer flag, computed from the oldest unanswered customer message. The inbox puts overdue chats first (except low-priority, likely-spam chats), then sorts by priority (URGENT > NORMAL > LOW) and then by longest waiting time. A hybrid classifier, logistic regression over TF-IDF word features plus keyword-rule features \[1\], \[2\], combined with keyword rules (a complaint keyword always wins, then the model is used if confident, then the other keyword rules, and otherwise the model's best guess, flagged as low-confidence), assigns each message one of 11 intents such as price, complaint and spam. Context rules raise the priority of customers who are chasing a reply. Other features include saved replies suggested by intent, overdue alerts, follow-up reminders, team notes, bulk actions, agent login and sending replies through the Instagram API.

All 108 automated server tests, 17 Python tests and 24 automated browser tests (including an accessibility audit with zero violations) pass, with 94.0% line coverage. An AI-assisted pre-submission code review (six AI review agents, each finding re-checked by three further AI agents and then verified by the developer) confirmed 26 defects, and all of them were fixed. A load test on a single laptop with embedded PostgreSQL (PGlite) sent 5,498 webhook events, including duplicate re-deliveries. It stored all 4,672 unique DMs exactly once, with no duplicates, and passed all six correctness checks; throughput was about 103 to 180 events per second across runs (p95 latency 227 ms and 139 ms). With about 2,000 chats, the inbox loaded in 18 to 28 ms. On a synthetic test set of 380 messages, the server's classification policy reached 79.2% accuracy, 78.1% macro-F1 and 54.1% complaint recall (optimistic, because of rule leakage; synthetic data). On 131 developer-written messages with unseen phrasings the same policy fell to 39.2% macro-F1, while an offline multilingual sentence-embedding model reached 63.0%, so the deployed model generalises poorly to new wording. Before a policy flaw found in the review was fixed, the figures were 76.1%, 73.9% and 21.6%. A demonstration with synthetic data is hosted on a free cloud web service with a free PostgreSQL database.

The project has clear limitations. All data is synthetic, and because the keyword rules were written after seeing all templates, both the keyword baseline and the rule-feature model behind the server policy are leaked, so their test scores are optimistic. The Instagram integration has been tested only against fakes that follow Meta's documented format, not against Meta itself. No pilot with a real business, real-message accuracy evaluation or usability study has been done yet.

**Keywords:** Instagram direct messages, customer support inbox, conversation lifecycle, response-time tracking, intent classification, TF-IDF, logistic regression, webhooks, PostgreSQL, React.

## Chapter 1: Introduction

### 1.1 Background

Many small businesses now sell directly through Instagram and do not run a separate online store. Customers find products through posts and stories and then send a direct message (DM). In that DM they ask about price, size, stock, cash-on-delivery (COD), shipping or the status of an order. They also use DMs for complaints, return and exchange requests and collaboration offers, and some of the incoming messages are spam. For these businesses the DM inbox serves as the sales counter, the customer support desk and the order-tracking channel.

This project began with a problem described by a co-founder of a business of this kind. Such accounts can receive more than 500 DMs a day, and the replies are handled by hand. At that volume, conversations get missed: some customers never receive a reply, some receive one late, and promised follow-ups are forgotten.

The native Instagram inbox is designed for personal messaging. It lists conversations by most recent message, so a newly active chat moves to the top. A customer who wrote several hours ago and is still waiting moves down the list as newer messages arrive, and long-waiting chats are pushed out of sight. This project adds information on top of the same conversations that is aimed at business use: a timer showing how long each customer has waited, an answered or needs-reply state, assignment of a conversation to a teammate, and the type of the customer's message. When several people share one account, the absence of assignment can lead to two people answering the same customer or to no one answering. This possibility is the design motivation for the assignment feature and the "also viewing" warning described later in the report.

Meta provides an official Instagram messaging platform \[6\]. Through it, a business application can receive incoming messages as webhook events and send replies through an API, subject to platform rules such as a limited window for replying after the customer's last message. With this interface, an external tool can organise the same conversations differently without the business moving its customers off Instagram.

### 1.2 Problem Statement

Small businesses that sell through Instagram and receive several hundred DMs a day cannot reliably answer every customer on time using the native inbox. The core problems are:

1. **Lost conversations.** The inbox orders chats by recency, so a chat that has waited longest is the least visible.
2. **No measure of waiting time.** Nothing shows how long a customer has waited or whether a reply target has been missed.
3. **No triage.** A complaint, a price question and a spam message look the same in the list. Urgent chats, such as complaints or customers sending repeated follow-ups, cannot be identified without opening each one.
4. **Repetitive replies.** Many questions recur (price, size, COD, delivery time), but each reply is typed again.
5. **No team coordination.** Several people share one account without assignment, internal notes, reminders or a record of who did what.
6. **No measurement.** The business has no data on median reply time, the share of replies sent on time, or customers who were never answered, so it cannot tell whether its handling is improving.

The problem addressed by this project is therefore to design, build and evaluate a web application that sits on top of an Instagram business account and is designed so that no customer conversation can be silently forgotten. The application should also help a small team prioritise and answer messages faster and should measure how well it does so.

### 1.3 Motivation

The motivation is practical. For a business that sells mainly through DMs, an unanswered message can mean a lost sale, and a late reply to a complaint can harm the shop's reputation. This project assumes that the main issue is ordering and visibility rather than effort: if the inbox surfaces the longest-waiting customers first, the same staff time can be directed to the conversations that need it most. This assumption has not yet been tested with a real business.

The project also provides a setting for several areas of computer science and software engineering:

- **Reliable event processing.** Meta may re-deliver webhook events and does not guarantee their order \[6\]. The system must store each message exactly once and stay correct under bursts of traffic.
- **Data modelling.** A conversation lifecycle (new, open, waiting on customer, resolved) has to be modelled together with a separate reply timer and overdue flag. This lets the inbox be ordered by waiting time and the metrics be derived from stored data.
- **Applied text classification.** Short, informal customer messages are classified into business-relevant types using TF-IDF-weighted word n-gram and keyword-rule features with logistic regression, combined at run time with keyword rules (a complaint keyword first, then the model if confident, then the other rules, then the model's guess) \[1\], \[2\], \[12\]. Because the data is synthetic, the evaluation also requires care about data leakage and the limits of the results.
- **Security.** The application handles customer messages and agent accounts. It therefore needs webhook signature verification, authentication, protection against common web attacks \[11\] and careful handling of personal data.

A further motivation is the requirement for honest evaluation. All data in this project is synthetic. The report therefore separates what has been measured (correctness, performance and classifier behaviour on synthetic data) from what is still unmeasured (real-message accuracy, live Instagram operation and effect on a real business).

### 1.4 Objectives

The project has the following objectives. Each one has a criterion for checking whether it has been met.

1. **No forgotten conversations.** Build an inbox in which every conversation has a lifecycle status and a reply timer, and in which overdue chats are listed first (except likely-spam chats), followed by priority and then the longest-waiting ones. *Criterion:* under a load test that sends about ten days of traffic at more than 500 DMs a day, including duplicate webhook deliveries, every unique message is stored exactly once, each customer has exactly one conversation, and no unanswered conversation is missing from the reply queue.
2. **Overdue detection against a configurable target.** Flag a conversation as overdue when its oldest unanswered customer message exceeds a configurable reply target (default 3600 seconds), and enforce the platform's reply window (default 24 hours) \[6\]. *Criterion:* automated tests of the lifecycle rules and the overdue and reply-window calculations pass.
3. **Message-type classification and priority.** Classify each incoming message into one of eleven types (price, size, availability, COD/shipping, order status, return/exchange, complaint, collaboration, spam, greeting, follow-up). Use the result together with context rules (for example, a customer chasing an unanswered message) to assign URGENT, NORMAL or LOW priority. *Criterion:* report accuracy, macro-F1, coverage and complaint recall on a held-out test set whose phrasings were not seen in training. Compare the results with a keyword baseline and state the limitations of synthetic data.
4. **Faster repeated replies.** Suggest saved replies that match the conversation's message type, and record whether each reply came from a saved reply and whether it was edited. *Criterion:* the system reports the share of replies started from a saved reply and the median reply time with and without one, ready for comparison in a pilot.
5. **Team workflow support.** Provide assignment, internal notes, follow-up reminders, bulk actions, an activity log and a warning when two agents open the same chat. *Criterion:* these features are covered by automated tests and work in an end-to-end walkthrough in the browser.
6. **Instagram integration and secure access.** Implement the code to receive and send messages through the official Instagram messaging interface \[6\]. This includes webhook signature verification, handling of replies typed in the Instagram app, and agent login. *Criterion:* integration behaviour passes tests against fakes that follow the documented message format, and the security checks listed in the evaluation chapter pass.
7. **Measurable outcomes.** Provide built-in metrics: conversations needing a reply, overdue conversations, median reply time, median first-response time and the share of replies sent within the target. Also provide a per-conversation report export that excludes message text. *Criterion:* these metrics are available through the dashboard and API, so a before-and-after study can be run with a business.
8. **Engineering quality.** Keep the system reproducible and maintainable. *Criterion:* automated server and Python test suites with line and branch coverage reported, a retraining procedure that reproduces the committed model, a structured, AI-assisted review of the code before submission with every confirmed defect fixed, and a public deployment for demonstration.

### 1.5 Scope and Limitations

#### Scope

The project delivers a working web application with the following parts:

- A Node.js and Express \[10\] server that receives Instagram-format webhooks, stores data in PostgreSQL \[7\] (PGlite \[8\] in local development), runs the overdue scheduler and serves a REST API.
- A React \[9\] dashboard containing the prioritised inbox, filters, search, reply box, saved replies, team features, keyboard shortcuts and a phone layout.
- A Python training pipeline for the message classifier based on scikit-learn \[1\]. The trained model is exported as JSON and run in Node.js, and a parity test checks that the Node.js and Python outputs agree.
- A simulator that generates synthetic, labelled DMs and replays them as webhook events, together with a load-testing script.
- A public demonstration deployment that uses synthetic data. It runs on a free cloud hosting plan with a hosted PostgreSQL database, because the embedded database needed more than the plan's 512 MB of memory. The demo inbox is reloaded when it was loaded more than six hours ago, and the server refuses to start in demo mode together with login or the real Instagram sender, so the demo data reset cannot erase real data.

#### Limitations

The following limitations apply to this work and are discussed again in the evaluation chapter:

- **Synthetic data only.** All messages used for development, demonstration and classifier evaluation are synthetic. No company data is used. Classifier scores on synthetic data are useful for comparing approaches but do not measure real-world accuracy. In addition, the keyword rules were written after all templates, including the test templates, had been seen. This makes the keyword baseline, the selected `word_hybrid` model (which uses rule hits as features) and the server's classification policy optimistic on this test set. Only the grouped cross-validation score of the `ngram` model is a leak-free estimate.
- **No live Instagram test.** The Instagram send, echo and username-lookup code has been tested only against fakes that follow Meta's documented format, not against the Meta platform itself. Going live requires a Meta developer app, a test account and Meta's review process.
- **Automated-reply echoes.** If the business account uses Instagram's own automated messages (for example, instant replies), the echoes of those messages are counted as replies and clear the reply timer. Such a conversation can therefore appear answered when no person has replied, unless those automated messages are turned off or filtered.
- **No pilot or user study.** The system has not been used by a real shop. Its effect on reply times has not been measured, and no usability study (for example, with the SUS questionnaire \[5\]) or formal accessibility audit has been carried out.
- **Single-process design.** Login throttling and the "also viewing" indicator are held in memory. The dashboard refreshes by polling, and webhooks are processed inline without a queue.
- **Text only.** Attachments are stored as placeholders, and the classifier handles text only.
- **Manual operations.** Instagram access tokens must be refreshed manually, and agent accounts are managed from the command line.

### 1.6 Organisation of the Report

The rest of this report is organised as follows:

- **Chapter 2 (Literature Review and Existing Systems)** reviews customer-support inbox concepts, the limitations of the native Instagram inbox at high volume, background on text classification, evaluation metrics, data leakage and annotator agreement, and messaging API constraints \[2\], \[3\], \[4\], \[6\].
- **Chapter 3 (Requirements Analysis)** sets out the stakeholders and user roles, the functional and non-functional requirements, the use cases and a feasibility study.
- **Chapter 4 (System Design)** describes the architecture, the conversation lifecycle and reply timer, the data model, the API, the classifier design, the user interface principles and the security design.
- **Chapter 5 (Implementation)** describes the technology stack and each module: the server, the webhook handling, the dashboard, the classifier pipeline, the saved replies, the team features and the Instagram integration code.
- **Chapter 6 (Testing and Evaluation)** reports the automated tests, code coverage, load testing, security checks, classifier evaluation, the browser walkthrough and the AI-assisted pre-submission code review (26 confirmed defects, all fixed), together with threats to validity.
- **Chapter 7 (Results and Discussion)** walks through the delivered system, assesses each objective above and discusses the classifier results and the limitations.
- **Chapter 8 (Conclusion and Future Work)** summarises the outcomes and outlines the next steps: live Instagram testing, evaluation on real anonymised data, a pilot with a business and a usability study.

## Chapter 2: Literature Review and Existing Systems

### 2.1 Introduction

This chapter reviews the concepts and techniques that DM Manager builds on and the systems that small businesses selling through Instagram already use. It has five parts. The first covers ideas from customer-support inboxes: service level targets, reply-time tracking, prioritisation and saved (canned) responses. The second sets out the limits of the native Instagram inbox when message volume is high. The third gives background on text classification, covering bag-of-words and TF-IDF features, logistic regression, keyword rules, macro-F1, data leakage and grouped cross-validation. The fourth discusses inter-annotator agreement. The fifth covers the limits of the messaging API, especially the 24-hour reply window. The chapter ends by stating the research gap that this project addresses.

Commercial customer-support and social-inbox products exist. Section 2.7 compares what three of them document for Instagram direct messages, using only their official help pages.

### 2.2 Customer-Support Inbox Concepts

#### 2.2.1 Service Level Targets and Reply-Time Tracking

In customer support, a service level target is a promise about how quickly a customer will get an answer, for example "every customer message answered within one hour". Support teams use such targets because a slow reply is often what a customer notices most. Tracking a target well depends on knowing exactly when the clock starts and stops. Common measures are:

- **First-response time:** the time from a customer's first message to the first reply from the business.
- **Reply time per turn:** the time from each unanswered customer message to the next reply. This captures follow-up questions as well as the first one.
- **Share of replies within target:** the proportion of replies sent before the target time ran out.
- **Backlog age:** how long the oldest unanswered conversation has been waiting.

These measures need a clear rule for when a conversation "needs a reply". A conversation in which the customer has written most recently and has not been answered needs a reply. One in which the business has replied and is waiting for the customer does not. DM Manager stores this state as a single timestamp, `needs_reply_since`, which holds the time of the oldest unanswered customer message. Its inbox ordering, overdue flag and reply-time metrics are all derived from this column (README, "Key design decisions"). The target itself can be configured (`SLA_SECONDS`), so each business can set its own.

#### 2.2.2 Conversation Lifecycle

Support tools usually give each conversation a status such as new, open, waiting on customer, or resolved. A status records where the conversation is in its workflow. Whether a conversation has passed its reply target is a separate question. If "overdue" were a status, the system would lose the information about which stage the conversation was in. For this reason, DM Manager uses the statuses `NEW → OPEN → WAITING_ON_CUSTOMER → RESOLVED` and computes "overdue" as a separate flag from the reply timer.

#### 2.2.3 Prioritisation

When more messages arrive than a team can answer at once, the order in which agents see conversations decides who waits. Two simple orderings are common:

- **Most recent first.** Good for staying up to date, but a conversation that is not answered soon slides down the list and drops out of sight.
- **Longest waiting first (first-in, first-out).** Fair to customers and directly tied to the reply-time target.

Support practice often adds a priority level on top of the queue, so that some message types, such as complaints, are handled before routine questions. The risk is that a low-priority message waits indefinitely. A common safeguard is to let any conversation that misses its target rise above conversations still within it. DM Manager orders the inbox by overdue first, then by priority (URGENT, NORMAL, LOW), then by waiting time. Likely-spam chats are still flagged overdue but do not jump the queue (README, decision 12).

#### 2.2.4 Canned (Saved) Responses

Many customer messages are repeats of the same few questions, such as price, size, payment method or delivery time. Support tools therefore keep a library of saved replies that an agent can insert and then edit. Saved replies make agents faster and answers more consistent. They also carry a risk: a saved reply sent without reading the customer's message can give a wrong or irrelevant answer. Two design choices reduce this risk. The agent always sees and can edit the text before sending, and suggestions are matched to the type of message. DM Manager follows both. It also records whether each sent reply came from a saved reply and whether it was edited, so the effect can be measured later instead of assumed.

### 2.3 Limitations of the Native Instagram Inbox at High Volume

The native Instagram inbox is built for conversation, not for a support workload. The project documentation notes that the native inbox is ordered by newest message, has no reply timers or overdue list, and does not track follow-ups or measure reply times per agent (docs/DEMO.md). For a business receiving many direct messages a day, this has several consequences:

1. **Unanswered conversations get buried.** When new messages keep arriving, a conversation that was not answered straight away moves down the list. Nothing in the list shows how long a customer has been waiting.
2. **No reply-time target or overdue signal.** The inbox does not show a configurable target or flag conversations that have missed one. A business therefore cannot easily tell whether it is meeting its own standard (docs/DEMO.md).
3. **No classification by message type.** A complaint and a greeting look the same in the list, so urgent messages cannot be brought forward systematically.
4. **No per-agent reply-time measurement.** When several people answer from the same account, the native inbox does not measure reply times per agent (docs/DEMO.md).
5. **No measurement.** Without reply-time records, a business cannot measure whether a change in staffing or process improved response times.

These points describe the needs this project was designed around. The problem was described by a co-founder of a small business selling through Instagram; it has not yet been validated through a formal user study. The project roadmap (README.md, Phase 4b) lists a pilot with one business, with before-and-after measurement, as future work.

### 2.4 Text Classification Background

DM Manager sorts each incoming message into one of 11 intents (price, size, availability, cod\_shipping, order\_status, return\_exchange, complaint, collab, spam, greeting, follow\_up), defined in `ml/LABELS.md`. This section covers the methods used and the evaluation issues they raise.

#### 2.4.1 Bag-of-Words and TF-IDF

The simplest way to turn text into numbers is the bag-of-words model. A message is represented by which terms it contains and how often, and word order is ignored \[2\]\[12\]. Terms can be single words (unigrams), word pairs (bigrams), or character sequences (character n-grams). Character n-grams help with spelling variants and informal writing, which are common in direct messages.

Raw counts give too much weight to words that appear everywhere. Term frequency-inverse document frequency (TF-IDF) weighting fixes this by multiplying a term's frequency in a message by a factor that falls as the term appears in more messages across the collection \[2\]. Rare, distinctive terms such as "COD" or "refund" then count for more than common ones.

The project compared three candidate feature sets (`ml/features.py`). The `ngram` and `hybrid` sets include character 3- and 4-grams. The selected model (`word_hybrid`, C = 1) uses word unigrams, word bigrams and keyword-rule hit features, with no character n-grams, a minimum document frequency of 2 and sublinear TF weighting (`ml/features.py`, `word_hybrid_features`; `ml/train.py`). The vocabulary line in `ml/reports/phase2_evaluation.md` reports 875 features of this kind (word unigrams and bigrams plus keyword-rule features, no character n-grams, minimum document frequency 2).

#### 2.4.2 Logistic Regression

Multinomial logistic regression is a linear classifier. It learns one weight per feature per class and turns the weighted sums into class probabilities with the softmax function \[12\]. It is a standard baseline for text classification because it trains quickly, works well with sparse TF-IDF features, and gives probabilities that can be used as confidence scores \[1\]\[12\]. A regularisation strength parameter, C in scikit-learn \[1\], controls the trade-off between fitting the training data and keeping weights small. Smaller C means stronger regularisation.

The probabilities matter in this project because the server only trusts the model when it is confident. The server policy has four steps: a matching complaint keyword always wins, because a missed complaint is the costliest error; otherwise the model is used if its confidence reaches the threshold (0.3); below the threshold the server falls back to the keyword rules; and if no rule matches, it uses the model's best guess and flags it as low confidence (`server/src/classifier/index.js`; `ml/reports/phase2_evaluation.md`). The trained model is exported as plain numbers (vocabulary, IDF weights, coefficients) and recomputed in Node.js. A parity test checks that the JavaScript and Python probabilities differ by less than 0.0001.

#### 2.4.3 Keyword Rules

Hand-written keyword rules, such as "a message containing 'COD' is about cash on delivery", are a common baseline. They need no training data, are easy to explain, and often have high precision. Their weaknesses are poor recall on phrasings the author did not foresee and the effort needed to maintain them. In this project the rules serve as a baseline, as extra features for the model, and as a safeguard: a complaint keyword overrides the model, because on the synthetic test set the model alone found only 21.6% of complaints while the rules found 54.1% (`ml/reports/phase2_evaluation.md`).

#### 2.4.4 Evaluation Metrics: Accuracy and Macro-F1

Accuracy is the share of messages labelled correctly. When classes have different sizes, accuracy can look good even if small classes are handled badly. For each class, precision is the share of predictions for that class that are correct, recall is the share of true members of the class that are found, and F1 is their harmonic mean \[2\]\[12\]. **Macro-F1** averages the per-class F1 scores with equal weight, so a rare class counts as much as a common one \[12\]. This project selects models by macro-F1 and reports complaint recall separately, because a missed complaint is treated as the most costly error (`ml/LABELS.md`, tie-break rule 1).

#### 2.4.5 Data Leakage

Data leakage happens when information from the test data affects training or model design, so the test score overestimates real performance. Two kinds of leakage matter here:

- **Near-duplicate leakage.** The synthetic dataset is generated from templates, so many rows are small variations of the same sentence. A random split would place variants of the same template in both training and test sets, and the model would be tested on phrasings it had effectively already seen.
- **Design leakage.** The keyword rules were written by someone who had seen all templates, including the test templates. Any score that uses the rules is therefore optimistic. The project's own report states this (`ml/reports/phase2_evaluation.md`).

#### 2.4.6 Grouped Cross-Validation

Cross-validation estimates performance by training and testing on several different splits of the training data \[1\]. When rows come in related groups, the split must keep each group entirely on one side. Otherwise near-duplicate leakage returns inside the cross-validation. Scikit-learn supports this through group-aware splitters \[1\]. In DM Manager, the train/test split is made by template, so test phrasings are never seen in training. Model selection uses 5-fold cross-validation grouped by template on the training data only. The confidence threshold is chosen from cross-validated training predictions, and the test set is used once, for reporting.

Table 2.1 shows why these precautions matter. The figures are taken from `ml/reports/phase2_evaluation.md` and are measured on synthetic data.

**Table 2.1: Selected synthetic-data results (957 training rows, 380 test rows, split by template)**

| Approach | Accuracy | Macro-F1 | Complaint recall | Note |
| --- | --- | --- | --- | --- |
| Keyword rules | 76.6% | 79.0% | 54.1% | Leaked (rules written after seeing all templates) |
| Model, word and character n-grams only (`ngram`, not selected) | 56.6% | 54.3% | 5.4% | No rule features |
| Model, word and rule features (`word_hybrid`, selected, always answers) | 75.3% | 73.3% | 21.6% | Uses leaked rule features |
| Server policy (complaint keyword, then model if confident, then rules, then model guess) | 79.2% | 78.1% | 54.1% | Uses leaked rules |

Before the complaint-keyword step was added, the server policy scored 76.1% accuracy, 73.9% macro-F1 and 21.6% complaint recall; the step was added after an AI-assisted pre-submission code review found that a low-confidence model could override a matching complaint keyword, so most complaints lost their URGENT priority (`docs/EVALUATION.md`, sections 4 and 6a). Because the gain comes from the leaked rules, it is likely optimistic, and complaint recall is still only about half. The grouped cross-validation macro-F1 of the n-gram-only model (50.3%) is the only leak-free estimate in the report. These numbers are useful for comparing approaches and finding failure modes. They are not estimates of accuracy on real customer messages.

### 2.5 Inter-Annotator Agreement

A classifier can only be as reliable as its labels. If two careful people often disagree on a message's label, the label definitions are unclear, and that level of agreement is a practical upper limit on what a model can be expected to achieve. Agreement is measured by having two annotators label the same messages independently.

Simple percentage agreement overstates reliability because some agreement happens by chance, especially when one label is common. **Cohen's kappa** corrects for this. It compares observed agreement with the agreement expected if both annotators labelled at random according to their own label frequencies \[3\]. A kappa of 1 means perfect agreement, and 0 means agreement no better than chance. Landis and Koch proposed widely used descriptive bands, under which values from 0.61 to 0.80 are called "substantial" and values above 0.80 "almost perfect" \[4\]. These bands are conventions, not strict thresholds.

The project includes a tool for this (`ml/agreement.py`). It draws a shuffled sample of anonymised messages, lets two people label them without discussion, and reports percentage agreement, Cohen's kappa (computed with scikit-learn \[1\]) and the disagreements per label. No real-message agreement study has been carried out yet, so no kappa value is reported. This is listed as future work in `docs/EVALUATION.md`.

### 2.6 Messaging API Constraints

Connecting to Instagram programmatically is done through Meta's Instagram Platform messaging API \[6\]. Its constraints shape the design of any tool built on it:

- **The 24-hour reply window.** A business can send standard replies only within 24 hours of the customer's last message \[6\]. The project's implementation makes this window configurable (`REPLY_WINDOW_HOURS`, default 24, in `server/src/config.js`), and the README marks the policy for re-checking against Meta's current documentation before going live (README, decision 7). A separate "human agent" option for later replies needs its own approval, and the project's setup guide marks this for verification against current documentation. A tool that lets conversations wait without limit is therefore not only slow but may lose the ability to reply at all. DM Manager refuses normal replies after the window has closed and shows agents the time remaining.
- **Webhooks and re-delivery.** Incoming messages arrive as webhook events, which may be delivered more than once and not necessarily in order. Storage must be idempotent. DM Manager enforces a unique platform message ID and inserts with `ON CONFLICT DO NOTHING`, and a reply only answers customer messages sent before it.
- **Echo events.** Replies typed in the Instagram app are sent back to the webhook as echo events. A tool must count these as replies, or reply-time metrics will be wrong.
- **Request signing.** Webhook payloads carry an HMAC signature (`X-Hub-Signature-256`), which the receiver should verify with the app secret, in line with general web security guidance \[11\].
- **Access and review.** The setup guide notes that a messaging app in development mode works only with accounts that have a role on the app, and that serving another business's account needs Meta's App Review. Long-lived tokens expire and must be refreshed.

The DM Manager implementation of these points has been tested only against fakes that follow the documented format. It has not yet been tested against the live Meta API.

### 2.7 Comparison with Existing Tools

Three kinds of tool already help businesses answer Instagram direct messages: the professional inbox in the Instagram app, the inbox in Meta Business Suite, and general helpdesk products with an Instagram channel, represented here by Zendesk. Table 2.2 compares what their official help pages document with DM Manager's features. The pages were read on 2 December 2026. "Not documented" means that no page read for this comparison describes the feature; it does not prove that the feature is absent. The full table, with every source, is in `docs/COMPARISON.md`.

**Table 2.2. Documented Instagram DM features of existing tools (official help pages, accessed 2 December 2026)**

| Feature | Instagram app (professional) | Meta Business Suite | Zendesk (Instagram channel) | DM Manager |
| --- | --- | --- | --- | --- |
| Configurable reply-time target with overdue flag | Not documented | Partial: an "identify unanswered messages" automation \[16\]; no configurable target documented | Yes: reply-time SLA policies, on higher paid tiers \[19\] | Yes |
| Inbox ordered overdue first, then priority, then waiting time | Partial: manual folders and flags \[14\] | Not documented | Partial: views, with missed targets highlighted \[19\] | Yes |
| Automatic classification of messages by type | Not documented | Partial: automatic replies on up to five exact keywords \[16\]; not classification | Not documented | Yes |
| Saved replies | Yes, with shortcuts \[14\] | Yes, suggested when relevant \[21\] | Yes, as macros (`docs/COMPARISON.md`) | Yes, suggested by message type |
| Assignment and private team notes | Not documented | Yes \[15\], \[17\] | Yes (`docs/COMPARISON.md`) | Yes |
| Reply-time metrics for Instagram | Not documented | Not documented for Instagram | Partial: SLA achieved and breached \[19\] | Yes |
| Messaging-window enforcement | Not documented | Not documented | Yes \[18\] | Yes |
| Cost | Free | Free | Paid per agent per month | Free, self-hosted |

The comparison changes how the project should be positioned. Meta Business Suite already provides, at no cost, much of a basic team inbox for Instagram: assignment, private notes, labels and saved replies. Those features alone would not justify a new tool. What no Meta page read for this comparison documents is the part DM Manager is built around: a configurable reply-time target with an overdue flag and overdue-first ordering, automatic classification by message type, and reply-time measurement for Instagram. A paid helpdesk such as Zendesk does document reply-time targets and messaging-window handling, so against helpdesks DM Manager's case is cost, simplicity and Instagram-specific defaults rather than unique functionality. Whether these differences shorten reply times for real sellers is the question the planned pilot must answer.

### 2.8 Research Gap

The review points to a gap between general-purpose support tooling and the needs of small businesses selling through Instagram:

1. **Support concepts are well established but not applied to this setting in a measurable way.** Reply targets, lifecycle states and longest-waiting-first queues are standard in customer support, but the native Instagram inbox lists conversations by recency and gives no reply-time measurement.
2. **Intent classification for short, informal commerce messages needs careful evaluation.** Messages such as "pp" or "hello??" are very short, others such as "kitna ka hai" mix Hindi and English in Latin script (`ml/LABELS.md`), and their meaning can depend on context. A greeting sent after a long wait is really a follow-up. Results on template-generated data can be inflated by near-duplicate and design leakage unless splits are grouped and limitations are stated.
3. **Platform constraints such as the 24-hour window turn reply delay into a risk of losing the customer**, so prioritisation has to be time-aware, not only topic-aware.

This project addresses the gap by combining (a) a reply-timer-centred inbox that orders conversations overdue first, then by priority, then by waiting time; (b) a transparent classifier evaluated with template-grouped cross-validation, explicit reporting of leakage, macro-F1 and complaint recall, together with context rules for follow-ups; and (c) built-in instruments for future validation: agent label corrections stored next to predictions, an inter-annotator agreement tool, and a per-conversation report CSV for before-and-after measurement. The project does not claim to have closed the gap. All current results come from synthetic data, and the live API test, the real-message evaluation and a pilot with a shop are still outstanding.

## Chapter 3: Requirements Analysis

### 3.1 Introduction

This chapter sets out what DM Manager must do and the constraints it must meet. The requirements come from the problem as a co-founder of an Instagram-based business described it, and from the design decisions recorded in the project repository. In short, small businesses that sell through Instagram and receive 500 or more direct messages (DMs) a day cannot keep up by hand. As a result, some customers never get a reply, some get one late, and follow-ups are forgotten.

No interviews, surveys or usability studies were carried out for this project. The stakeholders below are defined as roles, not as named participants. All data used during development is synthetic. The Instagram integration has been tested only against fakes that follow Meta's documented format \[6\], and no pilot with a real shop has taken place yet.

### 3.2 Stakeholders and User Roles

#### 3.2.1 Shop Owner

The shop owner runs a small business that sells through Instagram. The owner is responsible for customer satisfaction and for the business account. In this role the owner:

- connects the Instagram business account to the system (Meta developer app, access token, webhook);
- sets the reply-time target (the SLA, configured as `SLA_SECONDS`);
- creates and disables agent accounts through the command-line tool (`npm run agent -- add|reset|disable|enable|list`);
- edits the starter set of saved replies so that they match the shop's prices and policies;
- reviews the overview numbers and the report CSV to see whether customers are being answered on time.

#### 3.2.2 Support Agent

The support agent answers customer DMs day to day. This may be the owner or a member of a small team sharing one inbox. In this role the agent:

- signs in and works through the inbox queue;
- replies to customers, often starting from a saved reply;
- resolves, reopens and assigns conversations, and sets follow-up reminders;
- corrects wrong message-type labels;
- leaves internal team notes for colleagues.

#### 3.2.3 Metrics Examiner

The metrics examiner judges whether the system works. This may be the shop owner reviewing performance, or an academic evaluator assessing the project. The examiner does not handle conversations. Instead, the examiner reads:

- reply-time metrics from the overview and from `GET /api/stats`;
- the per-conversation report CSV (`GET /api/report.csv`), which contains no message text;
- classifier label statistics and corrected labels exported as training data (`GET /api/labels.csv?corrected=1`).

#### 3.2.4 External System: Instagram Platform

The Instagram messaging platform \[6\] is not a human user, but it is an actor in the system. It delivers customer messages and echoes of outgoing messages by webhook, and it receives replies through the Send API. In demonstration mode a synthetic simulator replaces it.

### 3.3 Functional Requirements

Priorities use three levels. **High** means the requirement is essential to the core aim that no conversation is forgotten. **Medium** means it substantially improves speed or teamwork. **Low** means it is a convenience. Every requirement below is implemented in the repository.

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-01 | Receive Instagram webhook events, including the `GET` verification handshake, and store each customer message. | High |
| FR-02 | Verify the `X-Hub-Signature-256` HMAC on every webhook using a constant-time comparison, and reject unsigned or tampered requests, whenever an app secret (`IG_APP_SECRET`) is configured. Instagram mode refuses to start without one. | High |
| FR-03 | Store each message exactly once, even when the same webhook is delivered more than once (idempotent ingestion). | High |
| FR-04 | Keep one conversation per customer, including when a new customer sends two messages at the same time. | High |
| FR-05 | Track each conversation's lifecycle status: NEW → OPEN → WAITING\_ON\_CUSTOMER → RESOLVED. Log every status change in an audit table. | High |
| FR-06 | Record when the oldest unanswered customer message arrived (`needs_reply_since`). Clear it on reply and set it again when a new customer message arrives. | High |
| FR-07 | Flag conversations as overdue when they have waited longer than the configured SLA, using a periodic scheduler. | High |
| FR-08 | Order the inbox by overdue first, then priority (URGENT > NORMAL > LOW), then longest waiting. | High |
| FR-09 | Let agents send replies, tracked as PENDING → SENT/FAILED. A failed send stays visible with a "Try again" option, and the chat keeps its reply timer. | High |
| FR-10 | Refuse normal replies more than 24 hours after the customer's last message, and show the time left in the dashboard. | High |
| FR-11 | Classify each customer message into one of 11 types (price, size, availability, COD/shipping, order status, return/exchange, complaint, collab, spam, greeting, follow-up). Output `unclassified` when no label can be given, and flag low-confidence guesses. A matching complaint keyword always yields `complaint`, so that a complaint never loses URGENT priority. | Medium |
| FR-12 | Mark a customer as "chasing" when a greeting or follow-up arrives while an earlier message is unanswered. Derive conversation priority from the topic and the chasing flag. | Medium |
| FR-13 | Let agents correct any message label. Store the correction alongside the prediction, never over it, and export corrected labels as CSV. | Medium |
| FR-14 | Provide inbox views and filters (to reply, overdue, assigned to me, follow-ups due, by message type), plus text search. | High |
| FR-15 | Let agents resolve a conversation and undo it. Reopening restores the reply timer, the overdue flag and the chasing flag. | High |
| FR-16 | Assign conversations to agents, individually or in bulk. Support bulk resolve and bulk mark-as-spam. | Medium |
| FR-17 | Suggest up to three saved replies matched to the conversation's message type, insertable by click or keys 1–3. Fill `{name}` with the customer's handle and select the first `[placeholder]`. | Medium |
| FR-18 | Let agents create, edit and delete saved replies. Record which saved reply each sent message came from and whether it was edited. | Medium |
| FR-19 | Alert agents when more chats become overdue or urgent, with a desktop notification in a background tab or an in-tab message otherwise. | Medium |
| FR-20 | Let agents set follow-up reminders (1 h, 4 h, tomorrow 10:00, 3 days or a custom time). Clear a reminder automatically when the customer writes, someone replies, or the chat is resolved. | Medium |
| FR-21 | Provide internal team notes per conversation that are never sent to the customer. With login on, only the author can delete a note. | Medium |
| FR-22 | Show customer details (first seen, message counts, current wait, order numbers found in the customer's messages) and an activity timeline from the audit log. | Low |
| FR-23 | Warn when another agent opened the same conversation in the last 15 seconds. | Low |
| FR-24 | Count replies typed in the Instagram app (echo webhooks) as replies without double-counting the system's own replies, whichever order the echo and the send result arrive in. | High |
| FR-25 | Look up and display Instagram usernames for new customers, and wait one hour before retrying a failed lookup. | Low |
| FR-26 | Authenticate agents with username and password. The server, not the client, decides who performed each action. | High |
| FR-27 | Compute metrics: chats needing a reply, overdue count, oldest wait, median reply time, share of replies within the SLA, median first-response time, and saved-reply usage statistics. | High |
| FR-28 | Export a per-conversation report CSV (first reply time, replies, median reply time, saved replies used) with no message text. | Medium |
| FR-29 | Provide keyboard shortcuts (`j`/`k`, `r`, `Ctrl+Enter`, `e`, `/`, `Esc`, `n`, `a`, `x`, `?`). Open the next conversation automatically after a reply or resolve, with an option to turn this off. | Low |
| FR-30 | Keep unsent drafts per conversation while switching chats, and mark conversations that have drafts in the list. | Low |
| FR-31 | Provide a synthetic message simulator and a demo-reset command (`npm run demo:reset`) for development and demonstration. On a hosted demo (`DEMO_SEED=true`), reload a fresh synthetic inbox when the current one was loaded more than 6 hours ago. | Medium |
| FR-32 | Give each conversation a shareable link (`/app?c=<id>`) that opens that conversation directly. | Low |

### 3.4 Non-Functional Requirements

#### 3.4.1 Performance

The figures below are **targets** derived from the problem statement. Measured results are reported in the Testing and Evaluation chapter.

- **NFR-P1:** Handle at least the stated volume of 500 DMs per day, including short bursts, without losing or duplicating any message.
- **NFR-P2:** New DMs appear in the dashboard within one refresh cycle. The dashboard polls every 3 seconds.
- **NFR-P3:** Inbox, search and statistics queries stay responsive enough for interactive use with an inbox of a few thousand conversations.
- **NFR-P4:** Webhook requests are answered quickly, because Meta expects a fast success response. Slow work such as username lookup is done after the response is sent.

#### 3.4.2 Security

The security requirements follow common web risks of the kind catalogued by the OWASP Top 10 \[11\].

- **NFR-S1:** Reject webhooks whose HMAC signature is missing or invalid whenever an app secret is configured (without one, the check is disabled and the server warns at startup). Refuse to start in Instagram mode without an app secret, an access token and authentication enabled.
- **NFR-S2:** Store passwords only as salted scrypt hashes. Keep sessions as random tokens in `HttpOnly`, `SameSite=Lax` cookies, and store only the SHA-256 of each token.
- **NFR-S3:** After 5 failed login attempts per name per address, or 20 per address for any name, within 15 minutes, block further attempts. Each attempt is counted before the password is checked, so parallel guesses cannot bypass the limit, and the memory used for this bookkeeping is bounded.
- **NFR-S4:** Accept only JSON for state-changing requests (other content types receive HTTP 415), which guards against cross-site form posts. Limit request bodies to 100 kB.
- **NFR-S5:** Use parameterised queries so that search input cannot cause SQL injection, and render message text as text so that scripts cannot run (cross-site scripting). Neutralise cells in CSV exports that begin with `=`, `+`, `-` or `@`, so that customer text cannot run as a spreadsheet formula.
- **NFR-S6:** Send security headers (`nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`) and `Cache-Control: no-store` on API responses.
- **NFR-S7:** Send the Instagram access token only in an `Authorization` header, never in URLs or logs.

#### 3.4.3 Usability

- **NFR-U1:** An agent can work through the queue entirely from the keyboard.
- **NFR-U2:** Every row shows why it is ranked where it is: a waiting time, shown in red when overdue, plus Overdue, Chasing and message-type tags.
- **NFR-U3:** The interface shows honest states: a loading skeleton instead of a false "inbox zero", and empty states that explain what an empty view means.
- **NFR-U4:** The layout works at phone width without horizontal scrolling, and supports light and dark modes.
- **NFR-U5:** Usability is intended to be measured with the System Usability Scale (SUS) \[5\] in a future study. No such study has been run yet.

#### 3.4.4 Reliability

- **NFR-R1:** No conversation can silently disappear. Failed sends keep the chat in "needs reply", and an accidental resolve can be undone.
- **NFR-R2:** Webhook processing tolerates re-delivery and out-of-order arrival. A reply answers only the customer messages sent before it.
- **NFR-R3:** The classifier running in Node.js must match the Python-trained model \[1\] to within 0.0001 in probability. An automated parity test enforces this.
- **NFR-R4:** The system fails loudly when misconfigured, for example when the port is in use, when Instagram mode is missing its secrets or has login turned off, or when the demo setting (`DEMO_SEED`), which wipes the database, is combined with login (`AUTH=on`) or Instagram mode (`SENDER=instagram`). In these cases it refuses to start instead of running half-configured.

#### 3.4.5 Privacy

- **NFR-PR1:** The report CSV contains no message text or notes.
- **NFR-PR2:** The public demo uses only synthetic data. No real customer data is stored in the repository or on the demo deployment.
- **NFR-PR3:** Real messages collected for future model evaluation must be consented and anonymised first; the repository includes an anonymiser tool (`ml/anonymize.py`).

#### 3.4.6 Maintainability and Portability

- **NFR-M1:** The same SQL runs on PGlite (PostgreSQL compiled to WebAssembly) \[8\] during development and on a hosted PostgreSQL server \[7\] in deployment.
- **NFR-M2:** Lifecycle rules are pure functions that can be tested in isolation. Server logic is covered by automated tests (`npm test`), and the Python data tools by their own tests (`npm run test:ml`). The test counts, coverage and the results of an AI-assisted pre-submission code review are reported in the Testing and Evaluation chapter.

### 3.5 Use Cases

#### UC-1: Receive a Customer Message

- **Actor:** Instagram platform (or the simulator)
- **Preconditions:** The webhook is verified, and the app secret is configured.
- **Main flow:**
  1. The platform sends a signed webhook event.
  2. The system checks the signature and rejects the request if it is invalid.
  3. The system creates or finds the customer's contact and conversation.
  4. The message is inserted. A duplicate delivery is ignored.
  5. The message is classified, and the conversation topic, chasing flag and priority are updated.
  6. If no reply timer is running, `needs_reply_since` is set.
  7. The system answers with a success response, then looks up the username in the background.

#### UC-2: Reply to a Conversation

- **Actor:** Support agent
- **Preconditions:** The agent is signed in. The conversation is inside the 24-hour reply window.
- **Main flow:**
  1. The agent opens the top conversation in the "To reply" view.
  2. The system shows up to three saved replies matched to the message type.
  3. The agent inserts one (key 1–3) and edits the selected placeholder.
  4. The agent sends the reply with `Ctrl+Enter`.
  5. The system records the reply as PENDING, sends it, and marks it SENT or FAILED.
  6. On success the reply timer is cleared, and the next conversation opens.
- **Alternative flow:** If the send fails, the failure is shown with "Try again", and the chat stays in "needs reply".

#### UC-3: Resolve and Undo

- **Actor:** Support agent
- **Preconditions:** The conversation is open.
- **Main flow:**
  1. The agent presses `e`.
  2. The status changes to RESOLVED, and the change is logged.
  3. An Undo option appears.
  4. If the agent selects Undo, the conversation is reopened with its reply timer, overdue flag and chasing flag restored.

#### UC-4: Correct a Message Type

- **Actor:** Support agent
- **Preconditions:** A message has a predicted label.
- **Main flow:**
  1. The agent selects a new label on the message bubble.
  2. The system stores the correction next to the original prediction.
  3. The conversation topic and priority are recalculated.
  4. The corrected row becomes available in the labels CSV export.

#### UC-5: Set a Follow-up Reminder and Note

- **Actor:** Support agent
- **Preconditions:** The conversation is open.
- **Main flow:**
  1. The agent opens the details panel.
  2. The agent chooses a reminder time and optionally adds a team note (`n`).
  3. When the reminder is due, the chat appears in "Follow-ups due", and an alert is shown.
  4. The reminder clears automatically if the customer writes, someone replies, or the chat is resolved.

#### UC-6: Bulk Triage

- **Actor:** Support agent
- **Preconditions:** Several conversations are visible in the list.
- **Main flow:**
  1. The agent selects rows (`x` or checkboxes).
  2. The agent chooses resolve, assign, or mark as spam.
  3. The system applies the action to each row. One failure does not stop the rest.
  4. Spam labels are stored as corrections, and a confirmation is shown.

#### UC-7: Review Performance Metrics

- **Actor:** Metrics examiner or shop owner
- **Preconditions:** Conversations and replies exist.
- **Main flow:**
  1. The examiner opens the Overview.
  2. The system shows chats needing a reply, overdue count, oldest wait, median reply time and the share of replies within the SLA.
  3. The examiner downloads the report CSV for per-conversation analysis.
  4. The examiner checks label statistics and saved-reply usage through `/api/stats`.

#### UC-8: Sign In

- **Actor:** Support agent
- **Preconditions:** Authentication is on, and an account has been created through the CLI.
- **Main flow:**
  1. The agent enters a name and password.
  2. The system checks the scrypt hash and issues a session cookie.
  3. All later actions are attributed to the session's agent.
- **Alternative flow:** After 5 failed attempts for one name from one address (or 20 from one address) within 15 minutes, login is blocked (HTTP 429).

### 3.6 Feasibility Study

#### 3.6.1 Technical Feasibility

The system uses widely documented open-source technologies: React for the dashboard \[9\], Express on Node.js for the API \[10\], and PostgreSQL for storage \[7\]. PGlite \[8\] removes the need for a separate database installation during development. The classifier, TF-IDF features \[2\] with logistic regression, is trained in Python with scikit-learn \[1\]. It is exported as plain numbers and evaluated in Node.js, so no Python runtime is needed in production.

Integration with Instagram depends on Meta's messaging API \[6\]: webhooks, the Send API and the 24-hour messaging window. That integration code is written but has not been tested against Meta itself. Going live on a test account owned by the developer requires a Meta developer app and that test account. Serving another business's account additionally requires Meta's App Review (docs/INSTAGRAM\_SETUP.md, step 9).

The main technical risk is classifier accuracy on real messages. The current evaluation uses synthetic data only, and the keyword rules that back up the model were written after seeing all the synthetic templates, so its figures are optimistic. Real data must be collected and labelled by two annotators, with agreement measured using Cohen's kappa \[3\] and interpreted on the Landis–Koch scale \[4\].

#### 3.6.2 Economic Feasibility

All software components are free and open source. The live demo runs on Render's free tier, as declared in `render.yaml`: one free web service, which serves the API and the built dashboard, plus one free PostgreSQL database. The free tier has these limits:

- The web instance has 512 MB of memory. The embedded PGlite database needed more than that, which is why the deployment uses hosted PostgreSQL instead.
- Instances sleep after about 15 minutes without visitors, and the first visit afterwards takes about a minute. Because the synthetic demo inbox is reloaded at startup when it was loaded more than 6 hours ago (and checked hourly while the instance stays awake), visitors still see current waiting times and open reply windows.
- Free databases have had a 30-day time limit.

These limits are acceptable for a demonstration. A business deployment would need a paid or self-hosted database. Its cost is not estimated here.

#### 3.6.3 Operational Feasibility

The system targets small teams that already work in the Instagram inbox. It adds a queue ordered by waiting time and does not replace the platform. Replies typed in the Instagram app are still counted, through echo webhooks, so agents can keep using their phones.

Several operational tasks remain manual:

- Agent accounts are managed from the command line; there is no admin screen.
- Long-lived Instagram access tokens must be refreshed by hand.
- Instagram's own automated replies, if enabled, would clear reply timers and should be turned off.
- Login throttling and the "also viewing" warning are kept in memory. This is adequate for one server process but would need a shared store to scale out.

Overall, the project is operationally feasible for a single small business. Its real-world benefit, that customers get answered faster, still has to be shown through a before-and-after pilot with a shop.

## Chapter 4: System Design

### 4.1 Architectural Overview

DM Manager is a single web service with four main parts: a webhook receiver, a REST API, a relational database and a browser dashboard. A background scheduler and an intent classifier run inside the same Node.js process. The design goal is one guarantee, that no unanswered customer message can drop out of sight, and the components exist to support that guarantee. Figure 4.1 shows the components and how a message flows through them.

![System architecture of DM Manager](diagrams/architecture.png)

**Figure 4.1.** System architecture: Instagram (or the simulator) sends signed webhooks to the Express API, which stores data in PostgreSQL; agents use the React dashboard.

**Webhook receiver.** Instagram delivers each customer message as an HTTP POST to `/webhook/instagram`, following Meta's messaging webhook format \[6\]. The router is mounted before the JSON body parser, because it needs the raw request bytes to check the `X-Hub-Signature-256` HMAC. Each payload is turned into a flat list of events of two kinds. An *inbound* event is a message from a customer. An *echo* is a message the business sent, including replies typed directly in the Instagram app. Storing echoes means a chat answered on a phone does not stay in "Needs reply" in the dashboard. Attachments are stored as the text `[attachment]`. The receiver replies only after every event has been stored. If any event fails, it returns HTTP 500 so that Meta retries the delivery.

**Express API.** The dashboard uses a REST API built with Express 5 \[10\]. Business logic lives in service modules (`services/conversations.js`, `savedReplies.js`, `workspace.js`, `profiles.js`) rather than in the route handlers.

**Database.** A small wrapper in `server/src/db.js` exposes the same `query`, `tx` and `close` interface over two back ends. When `DATABASE_URL` is set, it uses a PostgreSQL connection pool \[7\]. Otherwise it uses PGlite, an embedded build of PostgreSQL \[8\]. With PGlite, development and the automated tests run on the real PostgreSQL SQL dialect without installing a database server. The schema file runs at every start and uses only `CREATE ... IF NOT EXISTS` and `ADD COLUMN IF NOT EXISTS`, so older databases upgrade in place.

**Scheduler.** `scheduler.js` runs `markOverdue()` on a fixed interval (`SCHEDULER_INTERVAL_SECONDS`, default 15). A flag prevents two runs from overlapping.

**Classifier.** The intent model is trained in Python with scikit-learn \[1\] (Section 4.5). It is exported as plain numbers in `model.json` and evaluated by two short JavaScript modules (`classifier/index.js` and `classifier/features.js`, about 150 lines together), so Python is not needed at runtime.

**Sender.** Outgoing replies go through a pluggable sender. `SENDER=simulated` is used for demos and tests. `SENDER=instagram` calls Meta's messaging API \[6\]. The deployed demo uses the simulated sender. The system has not yet been tested end to end against the live Instagram API.

**Dashboard.** A React single-page application \[9\] is built into `client/dist` and served by the same Express process when `SERVE_CLIENT=true`. It refreshes data by polling every 3 seconds (`POLL_MS = 3000` in `App.jsx`). The address of the open conversation is kept in the URL (`/app?c=<id>`), so an agent can share a link that opens that conversation directly. The README records that server push (Server-Sent Events or WebSockets) is planned for later.

**Deployment.** `render.yaml` defines one free-plan web service and one free PostgreSQL database. A separate database is used because the embedded PGlite needed more than the 512 MB of memory that the free plan provides. The demo runs with `DEMO_SEED=true`, `AUTH=off`, `SENDER=simulated` and `SLA_SECONDS=300`. With `DEMO_SEED=true`, the server reloads a fresh synthetic inbox when the current one was loaded more than 6 hours ago; this is checked at startup and then every hour. The age is measured from when the demo was loaded, so visitors' replies cannot keep a stale inbox alive. Because this reload deletes all conversations, the server refuses to start when `DEMO_SEED` is combined with `AUTH=on` or `SENDER=instagram`. The webhook secret and verify token are generated randomly, so nobody can post fake webhooks to the public demo.

### 4.2 Conversation Lifecycle and the Reply Timer

#### 4.2.1 State machine

Each conversation is in exactly one of four states, defined in `server/src/stateMachine.js` and enforced by a `CHECK` constraint in the database:

| State | Meaning |
| --- | --- |
| `NEW` | A customer has written and no agent has opened the chat yet |
| `OPEN` | An agent has opened the chat, or the customer wrote again after a reply or resolution |
| `WAITING_ON_CUSTOMER` | The last action was a successfully delivered reply from the business |
| `RESOLVED` | Nothing is left to do, for example the customer said thanks or the chat was spam |

Transitions happen in two ways: automatically, when messages are sent or received, or manually, when an agent acts in the dashboard.

| Trigger | From | To | Source |
| --- | --- | --- | --- |
| Customer message arrives | none / `NEW` | `NEW` | `statusAfterInbound` |
| Customer message arrives | `OPEN`, `WAITING_ON_CUSTOMER`, `RESOLVED` | `OPEN` | `statusAfterInbound` |
| Agent opens the chat | `NEW` | `OPEN` | `markRead` |
| Reply delivered and no newer customer message is waiting | any | `WAITING_ON_CUSTOMER` | `statusAfterReply`, `applyReply` |
| Manual | `NEW` | `OPEN`, `RESOLVED` | `MANUAL_TRANSITIONS` |
| Manual | `OPEN` | `WAITING_ON_CUSTOMER`, `RESOLVED` | `MANUAL_TRANSITIONS` |
| Manual | `WAITING_ON_CUSTOMER` | `OPEN`, `RESOLVED` | `MANUAL_TRANSITIONS` |
| Manual | `RESOLVED` | `OPEN` | `MANUAL_TRANSITIONS` |

A manual change that is not in the table is rejected with HTTP 409. One rule matters most: a customer message never leaves a chat `RESOLVED`. If the customer writes again, the chat reopens. The only exception is a message that arrives late (for example, a webhook that Meta retries) and was sent before the business's last delivered reply. Such a message has already been answered, so it is stored but does not reopen the chat or restart its timer. Every change, automatic or manual, is written to `status_events` with the actor and a reason (`inbound_message`, `opened`, `reply_sent`, `reply_in_instagram_app`, `manual`). The state-machine functions are pure and do not touch the database, so they can be unit-tested on their own.

![Conversation lifecycle state machine](diagrams/lifecycle.png)

**Figure 4.2.** Conversation lifecycle (status) and the separate reply timer.

#### 4.2.2 The reply timer and "overdue"

"Overdue" is deliberately not a fifth state. A `NEW` chat and an `OPEN` chat can both be overdue. If overdue were a state, the system would lose track of which stage the chat had reached. Overdue is instead a timer that runs on top of the lifecycle. It is built on the column `conversations.needs_reply_since`:

- When an unanswered customer message arrives, `needs_reply_since = LEAST(needs_reply_since, message time)`. `LEAST` ignores `NULL`, so this starts the timer, or moves it back if an older message arrives late. The column therefore always holds the time of the *oldest* unanswered message.
- When a reply is delivered, the column is set to the earliest customer message that arrived after the reply. If there is none, it becomes `NULL`.
- Resolving a chat clears the timer, the overdue flag and any follow-up reminder.
- Reopening a chat, for example through "Undo", recomputes the timer from the message history: it finds the oldest inbound message after the last delivered reply. The overdue flag is recalculated as well, so an accidental resolve cannot hide a customer.

The scheduler sets `is_overdue = true` and records `overdue_at` for every conversation that is not `RESOLVED` and whose `needs_reply_since` is older than `SLA_SECONDS` (default 3600 seconds, 300 on the hosted demo). The "Needs reply" view, the overdue check, inbox ordering and the response-time metrics (`messages.response_seconds`) all come from this one column.

A second, independent timer models Meta's messaging window. `replyWindow()` computes when the window closes: `REPLY_WINDOW_HOURS` (default 24) after the customer's last message. `sendReply` refuses a reply with HTTP 409 once the window has closed. The configuration file notes that the current rule should be checked again in Meta's documentation \[6\] before the system goes live.

Sending a reply is split into three steps so that a failure is never silent. First, the message is stored as `PENDING`. Second, the sender is called, and no database lock is held during this network call. Third, the message is marked `SENT`, or `FAILED` with an error text. If delivery fails, the conversation is left unchanged and stays in "Needs reply".

### 4.3 Data Model

The schema (`server/src/schema.sql`) has nine tables: eight that hold the application's data and one small key-value table (`app_meta`) used for internal metadata. Columns added in later phases are included below.

| Table | Purpose | Key columns |
| --- | --- | --- |
| `contacts` | One row per Instagram user who has messaged the business | `id`, `ig_user_id` (UNIQUE), `username`, `created_at` |
| `conversations` | One thread per contact | `id`, `contact_id` (UNIQUE, FK), `status` (CHECK), `assignee`, `needs_reply_since`, `is_overdue`, `overdue_at`, `first_inbound_at`, `first_response_at`, `last_customer_message_at`, `last_message_at`, `last_message_preview`, `unread_count`, `intent`, `priority` (URGENT/NORMAL/LOW), `customer_chasing`, `remind_at`, `remind_set_by`, `created_at`, `updated_at` |
| `messages` | Every inbound and outbound message | `id`, `conversation_id` (FK), `platform_message_id` (UNIQUE), `direction` (INBOUND/OUTBOUND), `body`, `sent_at`, `delivery_status` (RECEIVED/PENDING/SENT/FAILED), `sent_by`, `response_seconds`, `error`, `intent`, `intent_confidence`, `intent_source`, `intent_low_confidence`, `intent_corrected`, `intent_corrected_by`, `intent_corrected_at`, `saved_reply_id` (FK), `saved_reply_edited` |
| `status_events` | Audit log of every status change | `id`, `conversation_id` (FK), `from_status`, `to_status`, `actor`, `reason`, `created_at` |
| `agents` | Staff accounts | `id`, `name` (UNIQUE; also a case-insensitive unique index), `password_hash`, `active` |
| `sessions` | Login sessions | `token_hash` (PK, SHA-256 of the token), `agent_id` (FK), `created_at`, `expires_at` |
| `saved_replies` | Reusable answer templates | `id`, `title`, `body` (with a `{name}` placeholder), `intent`, `use_count`, `active`, `created_by` |
| `conversation_notes` | Private notes between agents, never sent to the customer | `id`, `conversation_id` (FK), `author`, `body`, `created_at` |
| `app_meta` | Application metadata, for example when the hosted demo inbox was last loaded (used by `demo.js`) | `key` (PK), `value`, `updated_at` |

Three constraints carry correctness guarantees, not just structure:

1. `messages.platform_message_id UNIQUE` together with `INSERT ... ON CONFLICT DO NOTHING` makes webhook processing idempotent. A message that Meta delivers twice is stored once.
2. `conversations.contact_id UNIQUE` together with `INSERT ... ON CONFLICT` followed by `SELECT ... FOR UPDATE` stops two threads from being created when a new customer sends two messages at the same moment.
3. Intent corrections go into separate `intent_corrected*` columns and never overwrite the model's prediction. Model errors therefore stay measurable, and corrected rows can be exported as training data.

Partial indexes on `needs_reply_since` and `remind_at` (both `WHERE ... IS NOT NULL`) keep the overdue and follow-up queries limited to the rows that matter.

### 4.4 API Design

The API is JSON over HTTP. Every request that changes data must be sent as `application/json`; any other content type receives HTTP 415. When `AUTH=on`, every route below the login routes requires a valid session.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/webhook/instagram` | Meta verification handshake (`hub.mode`, `hub.verify_token`, `hub.challenge`) |
| POST | `/webhook/instagram` | Receive messages and echoes (signature-checked) |
| GET | `/health` | Liveness check used by the host |
| GET | `/api/auth/me` | Whether login is required, and the current agent |
| POST | `/api/auth/login` | Sign in; sets the session cookie |
| POST | `/api/auth/logout` | Sign out; deletes the session |
| GET | `/api/meta` | Agents, SLA, reply window, sender, intents, classifier information |
| GET | `/api/stats` | Counts per view and response-time metrics |
| GET | `/api/conversations` | Inbox list; `filter` = ALL, NEEDS\_REPLY, OVERDUE, URGENT, FOLLOW\_UP, MINE or a status; plus `q`, `assignee`, `intent` |
| GET | `/api/conversations/:id` | One conversation with messages, details and other viewers |
| POST | `/api/conversations/:id/read` | Mark as read (NEW becomes OPEN) |
| POST | `/api/conversations/:id/reply` | Send a reply, optionally from a saved reply |
| PATCH | `/api/conversations/:id/status` | Manual status change (checked against the state machine) |
| PATCH | `/api/conversations/:id/assignee` | Assign or unassign |
| POST | `/api/conversations/:id/notes` | Add a private team note |
| DELETE | `/api/notes/:id` | Delete a note |
| PUT | `/api/conversations/:id/reminder` | Set or clear a follow-up reminder |
| POST | `/api/conversations/bulk` | Apply one action to several conversations |
| PATCH | `/api/messages/:id/intent` | Correct a message's intent label |
| GET | `/api/labels.csv` | Export labels (`?corrected=1` for corrected rows only) |
| GET | `/api/report.csv` | Export the performance report (no message text or notes) |
| GET | `/api/saved-replies` | List saved replies |
| POST | `/api/saved-replies` | Create a saved reply |
| PUT | `/api/saved-replies/:id` | Update a saved reply |
| DELETE | `/api/saved-replies/:id` | Hide a saved reply (soft delete through `active`) |

The main error codes are: 400 for invalid input, 401 when no session exists (and, on the webhook, for a bad signature), 403 for a wrong webhook verify token, 404 for an unknown conversation, message or note, 409 for a forbidden state transition or a closed reply window, 413 for oversized bodies (the JSON limit is 100 KB), 415 for non-JSON writes, 429 for too many login attempts, 500 for unexpected server errors (the error handler in `app.js`, and a webhook delivery in which an event failed to store), and 502 when the sender fails.

### 4.5 Classifier Design

The classifier sorts each customer message into one of 11 intents: `price`, `size`, `availability`, `cod_shipping`, `order_status`, `return_exchange`, `complaint`, `collab`, `spam`, `greeting`, `follow_up`. Label definitions and tie-break rules are in `ml/LABELS.md`.

**Pipeline.**

1. *Preprocessing* (`features.js`, which must match `ml/features.py` exactly): lowercase the text, replace digit runs with `0`, and shorten any character repeated three or more times to two.
2. *Features.* The text is split into word tokens and runs of `?` or `!`. The `word_hybrid` analyser, which was selected, produces word unigrams, word bigrams and one indicator feature for each hand-written keyword rule that matches (`k:<intent>`). The vocabulary has 875 features.
3. *Weighting.* Sublinear TF-IDF, x\_j = (1 + ln count\_j) × idf\_j, then L2 normalisation \[2\].
4. *Model.* Multinomial logistic regression with a softmax over the 11 classes \[1\], \[12\].

**Model selection.** Three feature sets were compared (`ngram`, `hybrid`, `word_hybrid`) together with the regularisation strength C. The train/test split is by template, so test phrasings never appear in training. Model selection used 5-fold cross-validation grouped by template on the training data only. `word_hybrid` with C = 1 was selected; its cross-validated macro-F1 was 79.0%. The data is synthetic: 957 training rows and 380 test rows.

**Confidence threshold.** The threshold is the lowest value that gives at least 90% precision on cross-validated training predictions. That value is 0.3, which gave 73.8% coverage and 91.1% precision.

**Decision policy** (`classify()` in `server/src/classifier/index.js`, mirrored by `policy_decide` in `ml/train.py` so that the evaluation measures what the server runs):

1. If the `complaint` keyword rule matches, use `complaint`. A missed complaint loses URGENT priority, which is the costliest error this classifier can make.
2. Otherwise, if the model's top probability is at least 0.3, use the model's label.
3. Otherwise, if a keyword rule matches, use the rule's label.
4. Otherwise, use the model's best guess and mark it `lowConfidence`.

Step 1 was added after the pre-submission code review (Section 4.7) found that a low-confidence model prediction could override a matching complaint keyword.

If `model.json` cannot be loaded, the system falls back to the keyword rules, and messages that no rule matches become `unclassified`.

**Conversation-level rules** (`intents.js`) add context that a single message cannot provide. An unanswered complaint stays the conversation's topic. Greetings and follow-ups never replace a substantive topic. A greeting or follow-up that arrives while an earlier message is still unanswered marks the customer as *chasing*. Priority is URGENT for a complaint or a chasing customer, LOW for spam and NORMAL otherwise.

**Parity and evaluation.** A test fixture exported by `train.py` checks that the Node implementation reproduces the Python probabilities within 0.0001. On the synthetic test set (380 rows), the current server policy reaches 79.2% accuracy, 78.1% macro-F1 and 54.1% complaint recall (`ml/reports/phase2_evaluation.md`). Before the complaint rule was moved first, the policy reached 76.1%, 73.9% and only 21.6%. The keyword rules alone reach 76.6%, 79.0% and 54.1%. Complaint recall remains about one half, so complaints are still the weakest class. The keyword rules were written by someone who had seen every template, so any result that uses the rules is optimistic. The only leak-free estimate is the grouped-CV macro-F1 of the `ngram` model, 50.3%. Chapter 6 discusses these limits.

### 4.6 User Interface Design Principles

**Inbox ordering.** The native Instagram inbox lists conversations by most recent message, which pushes older unanswered chats out of view. DM Manager orders the inbox by need instead (`listConversations`):

1. Overdue chats first, except those with LOW priority (likely spam);
2. then by priority: URGENT, then NORMAL, then LOW;
3. then the customer who has waited longest (`needs_reply_since` ascending);
4. then the most recent message.

Priority never hides a chat. A NORMAL chat that waits too long becomes overdue and moves above every chat that is not overdue. Likely-spam chats are still flagged and counted, and they remain visible in the Overdue view in case the model mislabelled a real customer. The default view is "Needs reply".

**Keyboard-first operation.** The dashboard is designed for working through a queue quickly. Shortcuts listed in `ShortcutsHelp.jsx` include `j`/`k` (next/previous), `r` (reply), `1`/`2`/`3` (insert a suggested saved reply), `Ctrl+Enter` (send), `e` (resolve), `a` (assign to me), `n` (note), `x` (select for a bulk action), `/` (search), `Esc` and `?` (show the list of shortcuts). After a reply or a resolve, the next conversation opens automatically; agents can turn this off.

**Colour meaning.** Colours are defined as design tokens, each with a light and a dark variant, and each colour has a single meaning. `--late` (red) is kept for lateness and urgency only: overdue waiting times, urgent/complaint markers and overdue counts. `--warn` (amber) marks warnings. `--ok` (green) marks successful states. `--accent` (blue) marks interactive elements and the current selection. Every row shows one waiting time plus text tags (Overdue, Chasing, message type), so the meaning never depends on colour alone. Dark mode follows the system setting.

**Honest feedback.** The interface shows a loading skeleton instead of a false "inbox zero", keeps unsent drafts per conversation, offers a "Try again" option for failed deliveries, provides Undo after resolving, and shows how much of the reply window remains.

### 4.7 Security Design

The measures below address risk categories described in the OWASP Top 10 \[11\]. The security checks recorded in `docs/EVALUATION.md` section 5 (synthetic data) cover forged webhooks, login, cross-site writes, script injection, SQL injection via search, oversized bodies, report privacy and `npm audit`. The other measures in the table are part of the design and implementation but are not separately recorded as checks there.

| Risk | Design measure |
| --- | --- |
| Forged webhooks | HMAC-SHA256 check of `X-Hub-Signature-256` with the app secret, using a constant-time comparison. A wrong verify token receives 403. The server warns at startup if no secret is set. |
| Weak password storage | scrypt (N = 16384, r = 8, p = 1) with a random 16-byte salt per password; minimum length 10 characters |
| Session theft from a database leak | A random 256-bit token is sent in a cookie; only its SHA-256 hash is stored. Sessions expire after `SESSION_HOURS` (default 12). Changing a password or disabling an account deletes that agent's sessions. |
| User enumeration and password guessing | An unknown user is checked against a dummy hash, so both failure cases take the same time. In-memory throttling blocks after 5 failures per name and IP address, or 20 per IP address, within 15 minutes (HTTP 429). The number of tracked entries is capped, so random names cannot exhaust memory. |
| Impersonation | When `AUTH=on`, the acting agent comes from the session, and any `agent` field in the request body is ignored. |
| Cross-site request forgery | The cookie is `HttpOnly` and `SameSite=Lax`, and `Secure` over HTTPS. Writes must be JSON, which a cross-site HTML form cannot send without a CORS preflight. |
| Injection | All SQL is parameterised. LIKE wildcards in search terms are escaped. React escapes message text, so a script sent inside a message is displayed as text. |
| Clickjacking, caching and leaks | Headers `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`; `Cache-Control: no-store` on `/api/*`; the `x-powered-by` header is disabled |
| Resource abuse | Body limits: 100 KB for the API, 1 MB for webhooks |
| Spreadsheet formula injection | CSV cells that begin with `=`, `+`, `-`, `@`, a tab or a carriage return are prefixed with an apostrophe, so customer text opens as text rather than as a formula |
| Unsafe configuration | The server refuses to start with `SENDER=instagram` unless `IG_APP_SECRET`, `IG_ACCESS_TOKEN` and `AUTH=on` are set, and refuses `DEMO_SEED=true` together with `AUTH=on` or `SENDER=instagram` |
| Privacy | The report CSV contains no message text or notes. `ml/anonymize.py` is a first-pass anonymiser. It masks emails, URLs, UPI IDs, @handles and order IDs, replaces phone and other long numbers with zeros, masks names that follow an introduction such as "my name is" and names from a supplied list (`--names`), and flags rows that still need manual review. Secrets such as `IG_ACCESS_TOKEN` are read from environment variables and kept out of version control. |

Before submission, an AI-assisted code review was carried out: six AI review agents each examined one area (server logic, dashboard, security, deployment, the ML pipeline and documentation), every reported defect was re-checked by three further AI agents, and the developer verified each confirmed defect before fixing it. Twenty-six defects were confirmed and all were fixed, most with a regression test (`docs/EVALUATION.md` section 6a). Several of them shaped the design described in this chapter: the refusal to combine `DEMO_SEED` with real-customer settings, the complaint-first classifier policy, the handling of late webhook deliveries, the capped login throttling and the CSV formula protection.

Some limits are known and accepted for the current scale. Login throttling is held in memory, so it resets when the server restarts and cannot be shared across several server processes. The public demo runs with `AUTH=off`; this is safe there only because all of its data is synthetic. A deployment that handles real customer data must set `AUTH=on`, set `IG_APP_SECRET`, and serve the application over HTTPS.

### 4.8 Privacy and Data Retention

The system stores customers' messages, so privacy is part of the design. `docs/PRIVACY.md` lists every personal-data field, why it is kept and for how long. Three mechanisms limit what is held:

- **Minimal exports.** The report CSV contains no message text or notes.
- **Retention.** `RETENTION_DAYS` (default 0, meaning off) sets how long message text is kept. An hourly job finds RESOLVED conversations whose last activity is older than that, where last activity is the later of the last message and the last real status change, and replaces the text of their messages and notes with "\[removed by retention policy\]". The status is re-checked under a row lock, so a conversation reopened at that moment is skipped. Text is redacted rather than rows deleted, because reply-time metrics are computed from timestamps; deleting rows would silently change past metrics. A test confirms that the statistics and the report CSV are identical before and after redaction. Redacted messages are also excluded from exported training labels.
- **Erasure on request.** `npm run erase -- <id or @handle> [--dry-run]` deletes one customer's notes, status history, messages, conversations and contact record in a single transaction. An ambiguous handle is refused. The audit record keeps only the time and row counts, because a log naming the person would itself retain their data.

These mechanisms support principles found in India's Digital Personal Data Protection Act, 2023 \[20\], such as purpose limitation, erasure on request and reasonable security safeguards. This is a description of the design in general terms, not a legal assessment of compliance. Erasure does not reach Instagram itself, CSV files already downloaded, or backups.

## Chapter 5: Implementation

### 5.1 Overview of the Implementation

DM Manager is a JavaScript web application with three parts: a Node.js server (Express \[10\] with PostgreSQL \[7\]), a React \[9\] dashboard, and a separate Python pipeline (scikit-learn \[1\]) that trains the message-type classifier offline. The repository is an npm workspace with two packages, `server` and `client`. The root `package.json` requires Node.js 20 or later (`"engines": { "node": ">=20" }`). The README says the project was built on Node.js 24, and the hosted deployment sets `NODE_VERSION` to 24.

The work was done in four phases, and the git history broadly follows them. Phase 1 covers the inbox lifecycle and overdue tracking. Phase 2 adds intent classification and priority. Phase 3 adds saved replies and alerts. Phase 4 adds the Instagram integration code and agent login. This chapter describes how each part is implemented. All data used during development and in the hosted demo is synthetic. The Instagram integration has been tested only against fakes that follow Meta's documented format \[6\], not against Meta's live API, and the system has not yet been piloted with a business.

### 5.2 Technology Stack

The versions below are taken from `server/package.json`, `client/package.json` and `ml/requirements.txt`. The resolved versions in `package-lock.json` are the same as the declared minimums.

| Layer | Technology | Version | Where declared | Role |
| --- | --- | --- | --- | --- |
| Runtime | Node.js | >= 20 (built on 24) | root `package.json`, `render.yaml` | Server runtime, test runner (`node:test`) |
| Web framework | Express \[10\] | ^5.3.0 | `server/package.json` | HTTP API, webhook endpoint, static file serving |
| Database driver | pg (node-postgres) | ^8.23.1 | `server/package.json` | Connection pool for a PostgreSQL server |
| Embedded database | @electric-sql/pglite \[8\] | ^0.5.15 | `server/package.json` | PostgreSQL compiled to WebAssembly, used in development and tests |
| Database | PostgreSQL \[7\] | managed (version set by host) | `render.yaml` | Production data store |
| UI library | React / React DOM \[9\] | ^19.3.1 | `client/package.json` | Dashboard and landing page |
| Build tool | Vite | ^8.3.6 | `client/package.json` (dev) | Development server and production build |
| Vite plugin | @vitejs/plugin-react | ^6.3.0 | `client/package.json` (dev) | JSX transform for Vite |
| ML library | scikit-learn \[1\] | 1.8.0 | `ml/requirements.txt` | TF-IDF features, logistic regression, grouped cross-validation |
| Numerics | NumPy | 2.3.5 | `ml/requirements.txt` | Arrays used in training and evaluation |
| ML runtime | Python | 3.11+ | `README.md` | Needed only to retrain the model, not at runtime |
| Hosting | Render (blueprint) | — | `render.yaml` | One web service plus one managed PostgreSQL database |

The server has only three runtime dependencies. Password hashing (scrypt), HMAC signature checks, random tokens and HTTP calls to the Instagram API all use Node's built-in `crypto` module and `fetch`, so no third-party packages are needed for them. A small dependency set reduces the attack surface. The evaluation reports that `npm audit` found 0 known vulnerabilities (docs/EVALUATION.md, Section 5).

### 5.3 Module-by-Module Description

The server code is in `server/src/`. The table below gives the responsibility of each main module. The subsections that follow describe the behaviour that matters for correctness.

| Module | Responsibility |
| --- | --- |
| `schema.sql` | Tables: contacts, conversations, messages, status\_events, agents, sessions, saved\_replies, conversation\_notes, app\_meta (e.g. when the demo inbox was last loaded). Safe to run on every start. |
| `db.js` | One wrapper that exposes `query`, `exec`, `tx` and `close` for both PGlite and a PostgreSQL pool |
| `stateMachine.js` | Pure lifecycle functions: allowed transitions, overdue test, 24-hour reply window |
| `routes/webhook.js` | Webhook verification handshake, signature check, payload parsing |
| `services/conversations.js` | Ingestion, reply sending, echo handling, status changes, inbox queries, statistics |
| `intents.js`, `classifier/` | Conversation topic, "chasing" rule, priority, in-Node model inference |
| `services/savedReplies.js` | Saved reply storage, suggestions and placeholder rendering |
| `services/workspace.js` | Notes, reminders, customer details, presence, bulk actions, CSV report |
| `auth.js` | Agent accounts, sessions, login throttling |
| `instagram/client.js`, `senders/` | Meta API calls and the pluggable reply sender |
| `services/profiles.js` | Username lookup for new customers |
| `scheduler.js` | Periodic overdue detection |
| `demo.js` | Synthetic demo inbox seeding and refresh |

#### 5.3.1 Ingestion and Idempotency

Meta delivers each Instagram direct message to the server as a webhook. Meta may deliver the same webhook more than once \[6\]. `parseInstagramWebhook` in `routes/webhook.js` turns a webhook body into a flat list of events. Each event is one of two kinds. An `inbound` event is a message from a customer. An `echo` event is a message from the business, which Meta reports with the sender and recipient roles swapped. If a message has no text but has attachments, it is stored as `[attachment]`. Deleted messages and events without a message id (`mid`) are skipped.

`ingestInbound` in `services/conversations.js` stores one customer message inside a single database transaction. Three schema constraints make this safe:

- `contacts.ig_user_id` is `UNIQUE`, and the contact is created with `INSERT ... ON CONFLICT (ig_user_id) DO UPDATE`.
- `conversations.contact_id` is `UNIQUE`. The conversation is created with `INSERT ... ON CONFLICT DO NOTHING` and then locked with `SELECT ... FOR UPDATE`. This means two simultaneous first messages from a new customer cannot create two threads.
- `messages.platform_message_id` is `UNIQUE`. The message insert uses `ON CONFLICT DO NOTHING`, so a re-delivered webhook does not create a duplicate.

The webhook handler responds with HTTP 500 if any event failed to store. A non-2xx response makes Meta retry the delivery, and the idempotent insert makes that retry harmless. A retried webhook can arrive late. If the business has already sent a reply after the message's timestamp, the message is stored as answered and the conversation is not reopened and its timer is not restarted. Otherwise, the conversation's `needs_reply_since` column is set with `LEAST(needs_reply_since, <message time>)`, which starts the timer when it is empty and moves it back if an older message arrives late. This column holds the time of the oldest unanswered customer message. The "Needs reply" view, overdue detection, inbox ordering and response-time metrics are all computed from it.

The classifier runs before the transaction opens (`classify(text)`), so the database lock is not held during model inference.

#### 5.3.2 Reply Sending: PENDING to SENT or FAILED

`sendReply` delivers a reply in three steps, so that no database lock is held during a network call and no outgoing message goes untracked:

1. **Record.** In a short transaction, lock the conversation, check the 24-hour reply window (`replyWindow` in `stateMachine.js`, default `REPLY_WINDOW_HOURS=24`), and insert the message with `delivery_status = 'PENDING'`. If the reply started from a saved reply, store which one and whether the agent edited it.
2. **Send.** Call the configured sender outside any transaction.
3. **Finalise.** In a second transaction, mark the message `SENT`, store Meta's message id, compute `response_seconds`, and move the conversation to `WAITING_ON_CUSTOMER`. If the send fails, mark the message `FAILED` with the error text and leave the conversation unchanged, so it stays in "Needs reply".

The conversation changes state only after delivery succeeds. A failed reply is shown in the dashboard with a "Try again" link that puts the text back into the reply box.

#### 5.3.3 Echo Handling

Meta sends every outgoing business message back to the server as an echo webhook, including replies typed directly in the Instagram app \[6\]. `ingestEcho` records these as replies with `sent_by = 'Instagram app'`. Without this, a chat answered from a phone would keep showing as "waiting" and the response-time metrics would be wrong.

Echoes of replies sent from the dashboard can arrive in either order relative to the send call:

- **Echo after the send returns.** The echo's `mid` already exists, so it is treated as a duplicate.
- **Echo before the send returns.** In step 3 of `sendReply`, any row with the same `platform_message_id` is deleted and the PENDING row is kept, because the PENDING row records which agent sent the reply; the activity log entry is credited to that agent.

Both dashboard replies and echoes call one shared function, `applyReply`. It applies one rule: a reply answers only the customer messages sent before it. If a customer message has a later timestamp (for example, because webhooks arrived out of order), it remains unanswered, and `needs_reply_since` is set to that message's time.

#### 5.3.4 Follow-up Reminders

`setReminder` in `services/workspace.js` stores `remind_at` and `remind_set_by` on the conversation. The reminder time must be in the future and at most 30 days ahead (`MAX_REMINDER_DAYS`). A resolved conversation must be reopened before a reminder can be set. A due reminder (`remind_at <= now()`) makes the conversation appear in the "Follow-ups due" filter. Reminders clear automatically in three cases: `ingestInbound` clears them when the customer writes, `applyReply` clears them when someone replies, and `updateStatus` clears them when the chat is resolved. Setting or clearing a reminder is written to `status_events`, so it appears in the activity timeline.

#### 5.3.5 Saved Replies

Saved replies are rule-based by design. The system never generates text. `suggestSavedReplies` returns up to three replies for a conversation. Replies tagged with the conversation's message type come first, then general replies, and within each group the most-used come first. `renderSavedReply` replaces `{name}` with the customer's `@handle`. Bracketed placeholders such as `[price]` are left for the agent to fill in, and the dashboard selects the first one. A starter set of nine replies (`DEFAULT_SAVED_REPLIES`) is inserted on first start. Deleting a saved reply sets `active = false` instead of removing the row, so older messages that refer to it still resolve. Each sent message records `saved_reply_id` and `saved_reply_edited`. `GET /api/stats` uses these fields to report how often saved replies were used and edited, and the median reply time with and without them.

#### 5.3.6 Workspace Features

`services/workspace.js` contains the features a team needs when several agents share one inbox:

- **Team notes** (`conversation_notes`) are never sent to the customer. With login on, only the author can delete a note.
- **Customer details** include first-seen time, message and reply counts, and order numbers extracted from customer messages by a regular expression (`ORDER_RE`, 4 to 10 digits after "order", "order no.", "#" and similar).
- **Activity timeline**: the last 30 entries of `status_events` for the conversation.
- **"Also viewing" presence** is an in-memory map with a 15-second expiry (`VIEW_TTL_MS`). The dashboard polls every 3 seconds (`POLL_MS = 3000` in `client/src/App.jsx`). Because presence is kept in memory, it works correctly only with a single server process.
- **Bulk actions** (resolve, assign, spam) accept up to 100 conversations and process each one independently, so one failure does not undo the others. The spam action writes labels as corrections, not overwrites, so they can be reused as training data.
- **Report CSV** (`GET /api/report.csv`) has one row per conversation with timing facts. It includes no message text. Every cell passes through `csvCell`, which neutralises values that a spreadsheet would run as a formula (for example `=HYPERLINK(...)` in customer-chosen text).
- **Shareable chat links**: the dashboard keeps the open conversation in the address bar as `/app?c=<id>` (using `history.replaceState`, so Back still leaves the app), and opening such a link opens that conversation.

![Conversation view with details panel](screenshots/03-conversation-details.png)

**Figure 5.1.** An open conversation with suggested saved replies (left) and the details panel with order number, follow-up reminder, team note and activity timeline (right).

#### 5.3.7 Authentication

`auth.js` implements agent accounts without third-party libraries:

- Passwords are hashed with scrypt (N = 16384, r = 8, p = 1, 64-byte key) and a random 16-byte salt. The minimum password length is 10 characters.
- A session is a random 32-byte token sent in an `HttpOnly`, `SameSite=Lax` cookie. The cookie is marked `Secure` when the request arrived over HTTPS. Only the token's SHA-256 hash is stored, so a leaked database cannot be used to log in.
- When a name does not exist, login checks the password against a dummy hash, so a wrong name and a wrong password take about the same time.
- Login is throttled in memory: 5 failed attempts per name per address, or 20 per address, within 15 minutes, return HTTP 429. Each attempt is counted before any asynchronous work, so parallel guesses cannot slip past the limit, and the in-memory map is capped (`MAX_TRACKED = 10000`) so that random names cannot exhaust memory.
- The API router rejects any non-GET request that is not `application/json` with HTTP 415. Together with the `SameSite` cookie, this blocks cross-site form posts, which are a form of request forgery listed among common web risks \[11\].

With `AUTH=on`, the server takes the acting agent from the session and ignores any agent name sent by the browser. `index.js` refuses to start when `SENDER=instagram` is combined with `AUTH=off`, or when `IG_APP_SECRET` or `IG_ACCESS_TOKEN` is missing. It also refuses to start when `DEMO_SEED=true` is combined with `AUTH=on` or `SENDER=instagram`, because demo seeding deletes all conversations.

#### 5.3.8 Instagram Client and Sender Abstraction

`instagram/client.js` is a small client for two Graph API calls: sending a text message (`POST /{version}/{ig-user-id}/messages`) and looking up a username (`GET /{version}/{IGSID}?fields=username,name`) \[6\]. The access token goes in an `Authorization` header, never in the URL, so it does not appear in proxy or access logs. Each request has a 10-second timeout. Errors are wrapped in `InstagramApiError`, which marks a failure as retryable for HTTP 429 and 5xx responses and as not retryable for other 4xx responses. The host, API version and account id are all configuration values, because the code comments note that these change over time and must be re-checked against Meta's documentation before going live.

`senders/index.js` hides delivery behind a single `send({ recipientId, text })` interface. The simulated sender waits 50 to 200 ms and can be configured to fail at a set rate (`SIM_SEND_FAIL_RATE`). The Instagram sender calls the client above. Tests replace the sender with `setSender`. `services/profiles.js` looks up usernames for new customers after the webhook has already been answered. If a lookup fails, it is not retried for one hour (`RETRY_AFTER_MS`).

#### 5.3.9 Scheduler

`scheduler.js` runs `markOverdue` every `SCHEDULER_INTERVAL_SECONDS` (default 15). The function uses one `UPDATE` to flag every unresolved conversation whose `needs_reply_since` is older than the SLA (`SLA_SECONDS`, default 3600). A `running` flag stops two runs from overlapping. Overdue is a separate flag, not a lifecycle status, because both a NEW and an OPEN conversation can be overdue. Making it a status would lose which stage the conversation was in.

#### 5.3.10 Demo Seeding

`demo.js` builds a demo inbox from `server/simulator/data/synthetic_dms.json`. Customers are assigned to scenarios by position: answered (some on time, some late, some using saved replies), overdue, or new. Timings are relative to the SLA. The random number generator uses a fixed seed (`seed = 7`), so every reset produces the same inbox. Answered chats are inserted through the echo path so that they can be backdated. Whether a reply uses a saved reply is chosen independently of its delay, so the demo data does not build in a "saved replies are faster" result. On the hosted demo (`DEMO_SEED=true`), `refreshDemoIfStale` reloads the data at startup and in an hourly check when the demo was loaded more than 6 hours ago or never finished loading. Age is measured from a `demo_seeded_at` marker written only after seeding completes, not from the latest message, so visitors' replies cannot keep a stale demo alive and an interrupted load is redone. Otherwise, demo chats would pass the 24-hour reply window and replying would be blocked.

### 5.4 Key Algorithms

This section shows six short excerpts copied from the repository.

**1. Idempotent message insert.** This is the core of webhook idempotency. From `server/src/services/conversations.js`:

```js
    const inserted = await q.query(
      `INSERT INTO messages (conversation_id, platform_message_id, direction, body, sent_at, delivery_status,
                             intent, intent_confidence, intent_source, intent_low_confidence)
       VALUES ($1, $2, 'INBOUND', $3, $4, 'RECEIVED', $5, $6, $7, $8)
       ON CONFLICT (platform_message_id) DO NOTHING
       RETURNING id`,
      [conv.id, mid, text, ts, prediction.intent, prediction.confidence, prediction.source, prediction.lowConfidence],
    );
    if (inserted.rows.length === 0) return { duplicate: true, conversationId: conv.id };
```

**2. Failed delivery leaves the conversation in "Needs reply".** From `server/src/services/conversations.js`:

```js
  let delivery;
  try {
    delivery = await getSender().send({ recipientId: pending.igUserId, text: body });
  } catch (err) {
    await db.query(`UPDATE messages SET delivery_status = 'FAILED', error = $2 WHERE id = $1`, [
      pending.messageId,
      String(err.message).slice(0, 500),
    ]);
    // Conversation is untouched, so it still shows as "needs reply".
    throw new HttpError(502, `Reply could not be delivered: ${err.message}`);
  }
```

**3. Webhook signature verification.** The HMAC-SHA256 check uses a constant-time comparison. From `server/src/routes/webhook.js`:

```js
export function verifySignature(rawBody, header, secret) {
  if (typeof header !== 'string' || !header.startsWith('sha256=')) return false;
  const expected = crypto.createHmac('sha256', secret).update(rawBody).digest();
  const given = Buffer.from(header.slice('sha256='.length), 'hex');
  return given.length === expected.length && crypto.timingSafeEqual(given, expected);
}
```

**4. Overdue detection.** From `server/src/scheduler.js`:

```js
export async function markOverdue(now = new Date(), slaSeconds = config.slaSeconds) {
  const cutoff = new Date(now.getTime() - slaSeconds * 1000).toISOString();
  const { rows } = await getDb().query(
    `UPDATE conversations
        SET is_overdue = true, overdue_at = $2, updated_at = now()
      WHERE needs_reply_since IS NOT NULL
        AND NOT is_overdue
        AND status <> 'RESOLVED'
        AND needs_reply_since <= $1
      RETURNING id`,
    [cutoff, now.toISOString()],
  );
  return rows.map((r) => r.id);
}
```

**5. Chasing and priority rules.** A text model cannot tell whether "hello??" is a first greeting or a nudge after a long wait. The conversation context can. From `server/src/intents.js`:

```js
export function isChasing(unansweredOldestFirst) {
  return unansweredOldestFirst.slice(1).some((m) => m.intent === 'follow_up' || m.intent === 'greeting');
}

export function priorityFor(intent, chasing) {
  if (intent === 'complaint' || chasing) return PRIORITY.URGENT;
  if (intent === 'spam') return PRIORITY.LOW;
  return PRIORITY.NORMAL;
}
```

The inbox query in `listConversations` uses these values to sort conversations. Overdue conversations come first, except those with LOW priority. Then conversations are ordered by priority (URGENT, NORMAL, LOW), and then by `needs_reply_since` ascending, so the customer who has waited longest is first. This is the reverse of a newest-first inbox, in which old unanswered conversations move down out of view.

**6. TF-IDF vector in Node.** From `server/src/classifier/index.js`, inside `predictProba`:

```js
  const x = new Map();
  let norm = 0;
  for (const [j, c] of counts) {
    const v = (1 + Math.log(c)) * model.idf[j];
    x.set(j, v);
    norm += v * v;
  }
  norm = Math.sqrt(norm) || 1;
  const scores = model.coef.map((row, k) => {
    let s = model.intercept[k];
    for (const [j, v] of x) s += row[j] * (v / norm);
    return s;
  });
```

This code computes sublinear term frequency, (1 + ln count) × idf, followed by L2 normalisation \[2\]. It then computes one linear score per class. The function applies a softmax to these scores to get probabilities \[12\].

`classify` then applies the decision policy. If the complaint keyword rule matches, the message is labelled `complaint`, because a missed complaint loses URGENT priority, which is the costliest error. Otherwise, if the model's top probability is at or above the exported threshold, it uses the model's label. Otherwise it uses the first matching keyword rule. If no rule matches either, it uses the model's best guess and flags it as low confidence. The message is stored with its label source (`model`, `rules` or `none`).

### 5.5 Classifier Training and Export

The classifier assigns one of 11 intents to each message: price, size, availability, cod\_shipping, order\_status, return\_exchange, complaint, collab, spam, greeting and follow\_up. The labels and their tie-break rules are defined in `ml/LABELS.md`. The pipeline runs in three steps:

1. `ml/generate_dataset.py` builds a synthetic dataset and splits it by template. As a result, the test set contains only phrasings that do not appear in training. The current report lists 957 training rows and 380 test rows.
2. `ml/train.py` builds a scikit-learn \[1\] pipeline: `TfidfVectorizer(analyzer=features, sublinear_tf=True, min_df=2)` followed by `LogisticRegression(max_iter=3000, class_weight="balanced")`. The feature set (`ngram`, `hybrid` or `word_hybrid`) and the regularisation strength C are chosen by 5-fold `GroupKFold` cross-validation on the training data only, with templates as groups. The `word_hybrid` set, with C = 1, was selected (cross-validated macro-F1 79.0%).
3. The confidence threshold is chosen from cross-validated predictions on the training data. It is the lowest threshold whose precision is at least 90% (`TARGET_PRECISION = 0.90`). This gave a threshold of 0.3. The test set is used once, for reporting.

The feature extraction exists twice: once in `ml/features.py` and once in `server/src/classifier/features.js`. Both lowercase the text, map digits to `0`, collapse repeated characters to two, tokenise into Latin words and runs of `?` or `!`, and build word unigram and bigram features plus keyword-rule features (`k:<intent>`). The keyword rules are stored in one shared file, `server/src/classifier/keyword_rules.json`, which both languages read; Python compiles them in ASCII mode with an absolute end anchor so that they match exactly as JavaScript regular expressions do.

**Export.** `train.py` writes `server/src/classifier/model.json`. The file contains the format tag `tfidf-logreg-v1`, the analyzer name, the hyperparameters, the threshold, the classes, the feature vocabulary, the idf weights, and the coefficient and intercept arrays, all rounded to 6 decimal places. Python is therefore not needed at runtime. The Node server loads this file and does the same arithmetic. If the file is missing or has an unsupported format, the server falls back to keyword rules only and logs a warning.

**Parity test.** Two implementations of one model can drift apart without anyone noticing. To prevent this, `train.py` also writes `server/test/fixtures/classifier_parity.json`. It contains the first 60 test messages plus edge cases (an empty string, an emoji-only string, `"PRICE???"`, `"hiiiii"`, a Hinglish order query, and Devanagari, accented and trailing-newline texts), each with the probabilities computed by Python. The test `'JS inference matches the Python model (parity)'` in `server/test/classifier.test.js` checks two things for every sample: the Node top class must equal the Python top class, and the maximum absolute difference between the two sets of probabilities must be below `1e-4`.

**Reported results.** The following figures are taken from `ml/reports/phase2_evaluation.md`. They are measured on synthetic data and are not real-world accuracy. The pre-submission code review found that the earlier policy let a low-confidence model override a matching complaint keyword. On the test set, that policy reached 76.1% accuracy, 73.9% macro-F1 and only 21.6% complaint recall. With the complaint keyword checked first (the same rule in Node and in `train.py`, so the report measures what the server runs), the server policy reaches 79.2% accuracy, 78.1% macro-F1 and 54.1% complaint recall. The keyword baseline reaches 76.6% accuracy, 79.0% macro-F1 and 54.1% complaint recall. Complaint recall is still only about half, so complaints remain the weakest class. However, the keyword rules were written by someone who had seen every template, including the test templates, so these figures are leaked and optimistic. The report gives the grouped-CV score of the `ngram` model (50.3% macro-F1) as the only leak-free estimate. docs/EVALUATION.md (Section 4) records that retraining from scratch reproduces an identical model, apart from its timestamp, with the same scores.

**Real-data tools.** `ml/anonymize.py` removes phone numbers, emails, UPI ids, handles, order ids and names. `ml/agreement.py` computes percentage agreement and Cohen's kappa \[3\] between two labellers, which can be interpreted using the scale of Landis and Koch \[4\]. Eleven Python unit tests in `ml/tests/test_tools.py` cover these tools (`npm run test:ml`). No real messages have been collected or labelled yet.

### 5.6 Deployment

#### 5.6.1 Render Blueprint

`render.yaml` defines a Render blueprint with two resources:

- **One web service** (`plan: free`, `runtime: node`). The build command is `npm ci && npm run build`, which builds the React client into `client/dist`. The start command is `cd server && node --max-old-space-size=192 src/index.js`, and the health check path is `/health`. With `SERVE_CLIENT=true`, Express serves the built dashboard. Hashed asset files are cached for one year. Every route that is not under `/api` or `/webhook` returns `index.html`, and the client decides whether to show the landing page (`/`) or the dashboard (`/app`).
- **One managed PostgreSQL database** (`dm-manager-db`, `plan: free`). Its connection string is passed to the web service as `DATABASE_URL`.

The blueprint sets `DEMO_SEED=true`, `AUTH=off` (the public demo holds only synthetic data; the server refuses `DEMO_SEED` together with `AUTH=on` or `SENDER=instagram`), `SENDER=simulated`, `SLA_SECONDS=300` and `TRUST_PROXY=1`. Render generates `IG_APP_SECRET` and `IG_VERIFY_TOKEN` as random values, so nobody can post fake webhooks to the public demo. The live demo is at https://dm-manager-pfwi.onrender.com, with the dashboard at `/app`. The README notes that free instances sleep after a period without visitors and take time to wake, and that free databases have had a time limit, which should be checked against Render's current policy.

#### 5.6.2 Why PGlite Was Replaced on the Free Plan

During development, the application uses PGlite \[8\], which is PostgreSQL compiled to WebAssembly and runs inside the Node process. This removes the need to install a database, and the tests run against real PostgreSQL semantics using throwaway in-memory databases (`dataDir: 'memory://'`). `db.js` wraps PGlite and a `pg.Pool` behind the same interface, so the rest of the code uses the same SQL against either one.

The first Render deployment used the embedded database and failed with an out-of-memory error. The git history records two changes made after that:

1. Commit `458fc50`, "Reduce memory use on Render's free plan". The service was changed to start `node` directly instead of through npm, and the JavaScript heap was capped (`--max-old-space-size=192`), in an attempt to keep the embedded database within the free plan's 512 MB.
2. Commit `b5db6bc`, "Use Render's free PostgreSQL for the hosted demo". The commit message states that the embedded database needs more than the free plan's 512 MB. The blueprint now adds a managed PostgreSQL database, and the `pg` pool logs dropped idle connections instead of crashing (`pool.on('error', ...)`).

On the development laptop the embedded database alone took about 300 MB at startup. Because the database is now a separate service, the web process holds only the application, and the data survives web-service restarts.

### 5.7 Development Tools and Practices

**Version control.** The project uses git and is hosted at https://github.com/deepanshi-code/DM\_Manager. The history has 14 commits dated between 9 and 28 November 2026. Phases 1 and 2 each have their own commit ("Phase 1: Instagram DM inbox with lifecycle and overdue tracking" and "Phase 2: classify DMs by intent and prioritise urgent chats"), and Phases 3 and 4 were added together in one commit. Each commit message explains why the change was made. `.gitignore` excludes `.env`, the local database folder (`.data/`), build output, and all real data under `ml/data/real/` except its README, so secrets and customer messages cannot be committed by mistake.

**Configuration.** All settings are environment variables, read in one file (`config.js`). `server/.env.example` documents them. Secrets such as `IG_ACCESS_TOKEN` and `IG_APP_SECRET` are read only from the environment and are never logged.

**Automated tests.** Server tests use Node's built-in `node:test` runner (`npm test`) and run against real PostgreSQL through PGlite. The test files are `stateMachine`, `flow`, `classifier`, `phase3`, `phase4`, `workspace`, `http`, `demo` and `review-fixes`. They cover idempotent webhooks, both orders of echo arrival, late webhooks, the Send API request format and error handling (using an injected fake `fetch`), login and throttling, demo seeding and refresh, and full HTTP flows including signature and security-header checks. docs/EVALUATION.md, last measured on 6 December 2026, reports 108 of 108 server tests and 17 of 17 Python tests passing, with 94.0% line coverage, 87.2% branch coverage and 89.6% function coverage.

**AI-assisted code review.** Before submission, six AI review agents each checked one area (server logic, dashboard, security, deployment, ML pipeline and documentation). Every reported defect was given to three further AI agents instructed to disprove it, and only defects that at least two of them confirmed were kept; the developer then verified and fixed each one. Twenty-six defects were confirmed and all were fixed in one commit, most with a regression test in `review-fixes.test.js`, `demo.test.js` or the Python tests (docs/EVALUATION.md, Section 6a). The high-severity ones were demo seeding that could wipe real data, complaints losing URGENT priority, a hosted demo that could stay stale, and a dashboard that skipped the login screen when the server was unreachable on first load. Several fixes are described in the sections above.

**Simulation and load testing.** `npm run simulate` replays the synthetic messages as webhook events in the same format Instagram uses. It has options for bursts of messages and for duplicate deliveries (`--dup-rate`). `npm run loadtest` sends 5,498 webhook events from 1,500 customers. The evaluation reports that all six correctness checks passed: every unique message was stored exactly once, and no unanswered chat was hidden. On the development laptop, the latest run processed about 180 events per second (p95 latency 139 ms) and an earlier run about 103 events per second (p95 227 ms); speed varies between runs. Because the server code does not distinguish simulated events from real ones, the same code paths are exercised in development as in production.

**Design for testability.** Lifecycle rules (`stateMachine.js`) and priority rules (`intents.js`) are pure functions. Time is passed in as a parameter where it matters (`markOverdue(now)`, `setReminder(..., now)`, `enrichProfiles(..., now)`). External services can be replaced in tests (`setSender`, `setProfileLookup`, an injectable `fetch` in the Instagram client). These choices let behaviour that depends on time or on the network be tested without real waiting or real API calls.

**Known implementation limits.** The README lists these limits. The dashboard polls every 3 seconds instead of receiving pushed updates. Webhook processing happens inline, with no queue. Only text is handled. Login throttling and presence are kept in memory, so they assume a single server process. Agent accounts are managed only from the command line (`npm run agent`). Access tokens must be refreshed by hand. The Instagram integration has not yet been tested against Meta's live API.

## Chapter 6: Testing and Evaluation

### 6.1 Test Strategy

The goal of testing DM Manager was to show that the system behaves correctly when Instagram webhook traffic is realistic: re-delivered, out of order, bursty and sometimes hostile. A second goal was to show that the system stays usable for a small team that answers customer messages. Testing was planned in six layers. Each layer covers a different kind of risk.

| Layer | What it checks | Tooling |
| --- | --- | --- |
| Unit | Pure rules such as conversation lifecycle transitions, the overdue timer, the 24-hour reply window and order-number extraction | Node.js built-in test runner (`node:test`) |
| Integration (service level) | Services that run against a real PostgreSQL engine: idempotent webhook ingestion, ordering, priority, saved replies, notes, reminders, bulk actions and reports | `node:test` with PGlite, an embedded PostgreSQL \[7\], \[8\] |
| Integration over HTTP | The Express application \[10\] tested as a black box over real HTTP: webhook verification handshake, signature checks, the full agent flow, bad input and security headers | `http.test.js` |
| Load | Correctness and latency under multi-day message volumes, including re-deliveries and echoes of replies typed on a phone | `npm run loadtest` (`server/scripts/loadtest.js`) |
| Security | Forged webhooks, authentication, throttling, cross-site requests, injection, oversized bodies, report privacy and dependency vulnerabilities | Automated tests plus `npm audit`. The checked risks correspond to common categories in the OWASP Top 10 \[11\] |
| Manual end-to-end | Complete user flows in the browser dashboard (keyboard shortcuts, Undo, light/dark theme, phone width) | Walkthrough by hand in demo mode |

Two design choices affect how far the results can be trusted. First, the database tests do not use mocks. They run against PGlite, a WebAssembly build of PostgreSQL \[8\], so SQL behaviour such as constraints, `ON CONFLICT` handling and `ILIKE` escaping is exercised for real. Second, the Instagram Messaging API \[6\] is never called during testing. Its requests and webhook payloads are replaced by fakes written to follow the documented format. The tests therefore show that the implementation matches the developer's reading of the documentation. They do not show that it matches Meta's live behaviour (see Threats to Validity).

The machine-learning tools have their own Python test suite. The intent classifier is assessed by offline evaluation on a held-out synthetic test set, as described below.

### 6.2 Automated Test Suites

The server suite runs with `npm test` in `server/`. The Python suite for the anonymiser and the inter-annotator agreement tools runs with `npm run test:ml`. Table 6.1 lists the automated test files and what each covers.

**Table 6.1. Automated test suites**

| Suite | Focus |
| --- | --- |
| `stateMachine.test.js` | Allowed status changes; overdue treated as a timer rather than a status; 24-hour reply-window calculation |
| `flow.test.js` | Idempotent webhooks, the reply timer, message ordering, intent and priority assignment, Undo |
| `classifier.test.js` | The model running in Node.js gives the same probabilities as Python (difference below 1e-4); rule-based fallbacks |
| `phase3.test.js` | Saved replies: suggestions by message type, usage and edit tracking, validation, team statistics |
| `phase4.test.js` | Instagram integration and login: Send API request shape and error handling, echoes in both arrival orders, username lookup, login, sessions, throttling |
| `workspace.test.js` | Team features: notes, reminders (rules and automatic clearing), order numbers, presence ("also viewing"), the "Mine" view, bulk actions, the CSV report |
| `http.test.js` | Real HTTP: webhook handshake and signatures, full agent flow, security checks, malformed input, security headers |
| `demo.test.js` | Hosted demo: the synthetic inbox is loaded and refreshed according to when it was loaded, interrupted loads are redone, and wiping is refused in real-customer mode |
| `review-fixes.test.js` | Regression tests for defects found in the pre-submission code review: late webhooks, first-reply times, echo attribution, CSV formula injection and login throttling |
| `ml/tests/test_tools.py` | Python anonymiser and agreement (Cohen's kappa \[3\]) utilities |

#### 6.2.1 Results

`docs/EVALUATION.md` records the results from 2 December 2026 on a Windows 11 laptop with Node.js 24 and PGlite, after the defects found in the pre-submission code review had been fixed. The server suite has **108 tests, and all 108 pass**. The Python suite has **17 tests, and all 17 pass**.

Coverage was measured with Node's built-in coverage tool (`node --test --experimental-test-coverage "test/**/*.test.js"` in `server/`) on the current 101-test suite.

**Table 6.2. Code coverage (from `docs/EVALUATION.md`)**

| File | Line coverage |
| --- | --- |
| `services/conversations.js` | 99.4 % |
| `services/workspace.js` | 99.1 % |
| `routes/api.js` | 99.0 % |
| `routes/webhook.js` | 97.0 % |
| `demo.js` | 96.9 % |
| `auth.js` | 91.3 % |
| **All files** | **94.0 % of lines, 87.2 % of branches, 89.6 % of functions** |

The uncovered lines in `auth.js` handle password changes and enabling or disabling accounts. Only the command-line administration script uses them. The overall line figure is lowered mainly by start-up code in `index.js`, which is checked by running the server rather than line by line in tests. High line coverage shows that most code runs during tests. It does not show that every important case is checked. Branch coverage of 87.2 % means some conditional paths are not exercised.

#### 6.2.2 Automated Browser Tests

Nine end-to-end tests drive the real dashboard in Microsoft Edge with Playwright (`npm run test:e2e`). Each run builds the dashboard, starts a fresh server on a throwaway database with the synthetic demo inbox, and checks: inbox order (overdue first, matching the API); inserting a saved reply with key 1, typing over its placeholder and sending it; resolving and undoing; correcting a message-type label; setting a reminder and adding a team note; bulk assignment of two chats; the median reply time on the Overview screen; a `/app?c=<id>` deep link; and the `?` shortcuts help. All nine tests passed on three consecutive runs. They replace the manual walkthrough as the main guard against interface regressions, although the visual checks in light mode, dark mode and phone width were still done by hand.

#### 6.2.3 Accessibility Audit

An automated audit used axe-core 4.14.1 through Playwright, checking the WCAG 2.0 and 2.1 level A and AA rules on nine states: the front page, the inbox, an open conversation with the details panel, the Overview screen, the keyboard-shortcuts dialog, the saved-replies manager, the inbox at phone width, and the inbox and a conversation in dark mode. The first run found 165 failing elements, all rated serious, from two rules: text colour contrast (108) and accessible names that did not contain the visible label (57). They traced to seven causes, such as a secondary text colour of 3.2:1 against white and badges on coloured buttons. After the fixes the audit reports **zero violations in all nine states**, with no rules suppressed and no elements excluded; it now runs with the browser tests on every `npm run test:e2e`. The same tests check the keyboard: visible focus on the first 30 tab stops, focus kept inside the two dialogs (a gap the audit itself did not detect, now fixed), and Escape returning focus to the button that opened a dialog. Two keyboard weaknesses found in the first audit were then fixed and are covered by tests: each inbox row is now a single tab stop (its checkbox joins the tab order only once a bulk selection starts), and skip links at the top of the page jump to the conversation list or straight into the open conversation. An automated audit covers only machine-checkable rules, so this result means no machine-detectable failures in these states, not full WCAG 2.1 AA conformance; a screen-reader pass by a person is still needed. Details are in `docs/ACCESSIBILITY.md`.

### 6.3 Load Testing

The problem statement assumes a shop receives more than 500 direct messages a day. The load test sends about ten days of that volume, much faster than real time. It mixes in roughly 10 % duplicate re-deliveries, which imitate a retried webhook delivery, and echo events for replies that agents typed in the Instagram mobile app. The test checks correctness first and speed second, because a lost or duplicated customer message is a worse failure than a slow one.

**Table 6.3. Load test: correctness checks (5,498 webhook events, 1,500 customers)**

| Correctness check | Result |
| --- | --- |
| Every unique DM stored exactly once | PASS (4,672 / 4,672) |
| Every phone reply (echo) stored once | PASS (828 / 828) |
| No message stored twice (about 10 % re-deliveries ignored) | PASS (0 duplicates) |
| One conversation per customer | PASS (1,951 / 1,951) |
| No unanswered chat hidden from "To reply" | PASS (0 hidden) |
| No webhook answered with an error | PASS (0) |

**Table 6.4. Load test: throughput and latency**

| Scenario | Result |
| --- | --- |
| Steady load, 20 concurrent deliveries | Latest run: 5,498 events in 30.6 s, about 180 events/s; latency p50 107 ms, p95 139 ms, p99 177 ms. Earlier run: about 103 events/s, p95 227 ms |
| Burst: 500 new DMs over 50 concurrent connections | Latest run: all stored in 2.6 s, p95 343 ms. Earlier run: 4.6 s, p95 605 ms |
| Extreme burst: 500 connections at the same instant | The operating system refused 234 connections; after re-delivery, all messages were stored exactly once |
| Dashboard reads with about 2,000 chats and 5,500 messages | Latest run: inbox 18 ms, search 10 ms, statistics 17 ms, opening a chat 5 ms. Earlier run: 28, 19, 35 and 11 ms |

Speed varies between runs on the same laptop (other programs, power mode), so both runs are reported. At 500 messages a day, one message arrives about every three minutes on average. Sustained throughput of 100 to 180 events per second is therefore well above the stated requirement, even with allowance for peaks. The extreme-burst result shows the limit of one laptop running one process. Because the webhook handler is idempotent, refused deliveries could be retried without creating duplicates. This holds only if the sender retries. The project's design assumes that Meta retries failed webhook deliveries (README.md, "Idempotent webhooks"); this assumption should be checked against the Instagram Platform documentation \[6\], and the behaviour has not been observed against the live platform. All measurements come from one development machine with an embedded database. They should not be read as performance figures for the hosted deployment.

### 6.4 Security Testing

Security tests target the risks that matter most for an application that receives external webhooks and stores customer conversations. These include forged input, broken authentication, injection, cross-site request forgery and data exposure, which are common web-application risk categories in the OWASP Top 10 \[11\]. Most checks are automated in `server/test/http.test.js` and `server/test/phase4.test.js`. Report privacy is tested in `server/test/workspace.test.js`, and the dependency check is a manual `npm audit` run (`docs/EVALUATION.md`, sections 5 and 7). CSV formula injection and parallel password guessing, found later by the code review, are tested in `server/test/review-fixes.test.js`.

**Table 6.5. Security checks**

| Check | Method | Result |
| --- | --- | --- |
| Forged webhooks | Unsigned, wrong-signature and tampered bodies | Rejected (401); nothing stored |
| Webhook verify token | Wrong token in the subscription handshake | Rejected (403) |
| Login required (authentication on) | API calls without a session | 401 on every route except login |
| Impersonating another agent | Send `agent: "Rohan"` while signed in as a different user | Ignored; the session decides the agent |
| Password storage | Inspect the stored hash | Salted scrypt; never stored as plain text |
| Password guessing | 5 wrong attempts (also 30 sent in parallel) | Further attempts blocked for 15 minutes (429) |
| Cross-site form posts | Non-JSON write request | Refused (415); session cookie is `SameSite=Lax` and `HttpOnly` |
| Script in a message | `<script>` and `onerror` payloads delivered by webhook | Stored as text and rendered as text (React escapes output \[9\]) |
| SQL injection through search | `' OR 1=1 --`, `; DROP TABLE` | Treated as literal text; tables intact |
| Spreadsheet formula in a message | `=HYPERLINK(...)`, `+`, `-`, `@` at the start of a cell | Exported with a leading apostrophe, so it opens as text |
| Oversized requests | 200 KB request body | Refused (413) |
| Report privacy | Inspect the exported CSV | Contains no message text or notes |
| Dependencies | `npm audit` (manual run) | 0 known vulnerabilities |

These checks are targeted tests written by the developer. They are not a penetration test or an independent audit. They show that the listed attacks fail. They do not show that no other attack works.

### 6.5 Classifier Evaluation

DM Manager labels each incoming message with one of eleven intents, such as price, size, order status or complaint. The label sets the conversation's priority. The model is a logistic-regression classifier (scikit-learn \[1\]) on TF-IDF-weighted word n-grams and keyword-rule features, with balanced class weights (`ml/train.py`), using standard text-classification features \[2\], \[12\]. On its own, the model treats predictions below a confidence threshold as `unclassified`. The server runs a combined policy instead: a complaint keyword always wins; otherwise the model is used if confident, then the other keyword rules, and otherwise the model's best guess, flagged as low-confidence.

#### 6.5.1 Data and split

All data is **synthetic**. It was generated from message templates by `ml/generate_dataset.py`. The split has 957 training rows and 380 test rows. The split is made **by template**, so the test phrasings never appear in training. Model selection used grouped 5-fold cross-validation on the training set, with templates as groups. The feature set and regularisation strength C were chosen by macro-F1.

**Table 6.6. Model selection (grouped 5-fold CV on training data)**

| Feature set | Best C | CV macro-F1 |
| --- | --- | --- |
| `ngram` | 1 | 50.3 % |
| `hybrid` | 0.3 | 57.4 % |
| `word_hybrid` | 1 | 79.0 % |

`word_hybrid` (C = 1) was selected. It has a vocabulary of 875 features: word unigrams and bigrams plus keyword-rule features, with no character n-grams and min\_df = 2 (the `ngram` and `hybrid` sets also include character 3- and 4-grams). The confidence threshold was chosen on cross-validated training predictions. The rule was to take the lowest threshold whose precision is at least 90 %. This gave **0.3**, with 73.8 % coverage and 91.1 % precision on the training predictions.

#### 6.5.2 Leakage caveat

The evaluation report warns about an important bias. The keyword rules were written by someone who had seen **all** templates, including the test templates. The keyword baseline has effectively seen the test set, so its test-set score is optimistic. The `hybrid` and the selected `word_hybrid` feature sets use the rule outputs as features, so they inherit the same leak, and so does the server policy, which applies the rules directly. The grouped-CV score of the plain `ngram` model is the only leak-free estimate in the report. The rows in Table 6.7 therefore help compare approaches and find failure modes. They are not estimates of real-world accuracy.

**Table 6.7. Test-set results (synthetic, 380 rows)**

| Approach | Accuracy | Macro-F1 | Coverage | Precision when answered | Complaint recall |
| --- | --- | --- | --- | --- | --- |
| Keyword rules (leaked) | 76.6 % | 79.0 % | 87.4 % | 87.7 % | 54.1 % |
| Model `ngram` (always answers) | 56.6 % | 54.3 % | 100.0 % | 56.6 % | 5.4 % |
| Model `hybrid` (always answers; leaked features) | 62.6 % | 59.9 % | 100.0 % | 62.6 % | 5.4 % |
| Model `word_hybrid` (always answers) | 75.3 % | 73.3 % | 100.0 % | 75.3 % | 21.6 % |
| Model `word_hybrid` (threshold 0.3) | 66.8 % | 72.7 % | 77.6 % | 86.1 % | 21.6 % |
| Earlier server policy: model if confident, then rules, then model guess | 76.1 % | 73.9 % | 100.0 % | 76.1 % | 21.6 % |
| Current server policy: complaint keyword, then model if confident, then rules, then model guess | 79.2 % | 78.1 % | 100.0 % | 79.2 % | 54.1 % |

Coverage is the share of messages that the system labels itself. Accuracy counts `unclassified` as wrong, so it is lower than precision when answered.

The change of server policy came from the pre-submission code review (Section 6.6.2). Under the earlier policy, any model prediction above the low confidence threshold of 0.3 overrode a matching complaint keyword, so most complaints lost their URGENT priority. The current policy checks the complaint rule first. The same rule is used in the Node.js server and in `ml/train.py`, so the evaluation report measures the policy the server actually runs.

**Table 6.8. Per-class results, `word_hybrid` with threshold (test)**

| Intent | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| availability | 53.8 % | 38.9 % | 45.2 % | 36 |
| cod\_shipping | 100.0 % | 78.8 % | 88.1 % | 33 |
| collab | 100.0 % | 83.3 % | 90.9 % | 36 |
| complaint | 100.0 % | 21.6 % | 35.6 % | 37 |
| follow\_up | 100.0 % | 34.4 % | 51.2 % | 32 |
| greeting | 70.0 % | 72.4 % | 71.2 % | 29 |
| order\_status | 81.6 % | 91.2 % | 86.1 % | 34 |
| price | 93.8 % | 88.2 % | 90.9 % | 51 |
| return\_exchange | 96.2 % | 80.6 % | 87.7 % | 31 |
| size | 76.3 % | 74.4 % | 75.3 % | 39 |
| spam | 100.0 % | 63.6 % | 77.8 % | 22 |

#### 6.5.3 Error analysis

The most serious weakness of the model on its own is **complaint recall of 21.6 %**. A missed complaint is the most costly error, because an unhappy customer may wait at normal priority. In the confusion matrix of the thresholded model, 17 of the 37 complaints fell below the threshold (`unclassified`); in the deployed policy these messages fall through to the keyword rules or a low-confidence model guess instead. Another 7 were predicted as `order_status`, 4 as `size` and 1 as `availability`. The confident mistakes follow clear patterns. "Item missing from my parcel" is read as an order-status query, and "you sent the wrong size and nobody is replying" is read as a size question. Short follow-ups such as "hello??" are confused with greetings. Checking the complaint keyword first raises the deployed policy's complaint recall to 54.1 %, the same as the keyword rules, but that number is leaked, and even so about half of the complaints are still missed: for example, "Paid 3 days ago, no confirmation yet!!" contains no complaint keyword, so the model's low-confidence guess (16 %) is shown to the agent marked as unsure. Complaints therefore remain the weakest class. Real, labelled messages are needed to measure how well any approach handles complaints.

#### 6.5.4 Reproducibility

`python ml/generate_dataset.py` followed by `python ml/train.py` rebuilds the dataset and retrains the model from scratch. The new `model.json` is identical to the committed file apart from its timestamp (checked twice), and every score in the evaluation report is unchanged. The `classifier.test.js` suite checks that the JavaScript inference used by the server gives the same probabilities as the Python model, with differences below 1e-4.

#### 6.5.5 Cost-Aware Complaint Threshold

Because a missed complaint is the costliest error, a further policy step was tested: classify a message as a complaint whenever the model's probability of complaint reaches a threshold τc, even if another class scores higher. τc was chosen on the training data only, using the same grouped 5-fold cross-validation, by minimising 5 × missed complaints + 1 × false alarms. The 5:1 cost ratio is a stated assumption, not a measured value. The chosen value was 0.2 (cross-validated complaint recall 75.6 % and precision 93.2 % for the model alone).

On the test set the step **changed no decisions**: accuracy, macro-F1 and complaint recall stayed at 79.2 %, 78.1 % and 54.1 %. All test complaints the model flags at 0.2 already match a complaint keyword. The 17 complaints still missed come from two phrasings, a package that arrived opened and a payment not yet confirmed, whose predicted probability of complaint is 0.08 to 0.11, close to a uniform guess over 11 classes. No threshold can catch them without a flood of false alarms (95 in cross-validation at 0.10). The step is kept because it costs nothing on this data and may help on real messages, but this negative result shows that complaint recall needs better features or real data, not threshold tuning. The selection procedure was changed once, from simulating the whole policy to scoring the model alone, before any test result with the step was computed; `ml/reports/phase2_evaluation.md` reports both.

#### 6.5.6 Uncertainty, Calibration and Ablation

The single-number results above hide how uncertain they are. `ml/analysis.py` adds four checks; all are reproducible with fixed seeds, and nothing is tuned on the test set.

**Confidence intervals.** 95 % bootstrap intervals were computed by resampling whole templates (2,000 resamples), because rows generated from one template are correlated. The test set contains only 50 templates and just 5 complaint templates, so the intervals are wide.

**Table 6.9. Test results with 95 % template-bootstrap intervals (synthetic, 380 rows)**

| System | Accuracy | Macro-F1 | Complaint recall |
| --- | --- | --- | --- |
| Server policy | 79.2 % \[69.9, 88.2\] | 78.1 % \[67.1, 87.5\] | 54.1 % \[10.5, 100.0\] |
| Model alone (most probable class) | 75.3 % \[66.0, 84.1\] | 73.3 % \[62.4, 82.8\] | 21.6 % \[0.0, 58.5\] |
| Keyword baseline (leaked) | 76.6 % \[67.3, 85.2\] | 79.0 % \[67.4, 87.3\] | 54.1 % \[10.5, 100.0\] |

On paired resamples the policy beats the model alone (macro-F1 +4.8 points, interval +0.8 to +10.2), but its difference from the keyword baseline (−0.9 points, interval −7.0 to +6.7) includes zero: this test set cannot tell the policy and the leaked rules apart.

**Calibration.** The expected calibration error is 0.303 and the Brier score 0.454 (a uniform guess scores 0.909). The model is under-confident: in the 0.2–0.3 confidence bin, for example, 56.8 % of answers are correct. The 0.3 threshold therefore works as a ranking cut-off (86.1 % precision on test, interval 77.2–93.8 %), but the probabilities should not be shown to agents as percentages.

**Ablation.** Grouped cross-validation on the training data shows how much the model depends on the keyword-rule features: word n-grams alone reach 38.2 ± 10.9 % macro-F1, rule features alone 82.9 ± 9.8 %, and both together (the deployed model) 79.0 ± 11.4 %. Removing the rule features costs about 41 points. Because the rules were written after seeing all templates, **the deployed model's synthetic-data performance comes mostly from leaked rules**, not from what it learned from text.

**Learning curve.** Macro-F1 still rises between 80 % and 100 % of the training templates (+3.4 points for the deployed features), so more varied data, especially new phrasings, should still help.

#### 6.5.7 Robustness to Unseen Phrasings and a Semantic Baseline

To test generalisation beyond the generator's templates, a **challenge set** of 131 messages (27 complaints) was written by the developer: typos, Hinglish in Latin script, emojis, very short messages and complaints that avoid every complaint keyword. No row matches a training or test row after normalisation. It is used only for evaluation, never for training or tuning. Because one person wrote it after seeing the model's failure modes, it is a stress test, not an unbiased estimate.

A **sentence-embedding baseline** was also evaluated offline: the multilingual model paraphrase-multilingual-MiniLM-L12-v2 encodes each message, and logistic regression classifies the embedding. Its regularisation constant, confidence threshold and complaint threshold were chosen on the training data only, with the same grouped cross-validation. A combined model concatenates the embedding with the deployed TF-IDF and rule features.

**Table 6.10. Synthetic test set versus challenge set (macro-F1, complaint recall)**

| Approach | Test macro-F1 | Test complaint recall | Challenge macro-F1 | Challenge complaint recall |
| --- | --- | --- | --- | --- |
| Keyword rules alone | 79.0 % | 54.1 % | 27.0 % | 0.0 % |
| Deployed model alone | 73.3 % | 21.6 % | 40.7 % | 18.5 % |
| Embedding model alone | 65.7 % | 27.0 % | 61.1 % | 48.1 % |
| Server policy, deployed model | 78.1 % | 54.1 % | 39.2 % | 22.2 % |
| Server policy, embedding model | 78.2 % | 56.8 % | 63.0 % | 51.9 % |
| Server policy, combined model | 78.8 % | 56.8 % | 60.1 % | 59.3 % |

The results separate clearly. On the synthetic test set all three policies are roughly tied, because the leaked rules dominate. On unseen phrasings the deployed model collapses (39.2 % macro-F1, 22.2 % complaint recall), while the embedding model keeps 63.0 % macro-F1 and catches about half of the complaints, including 9 of the 21 that the deployed policy misses. Without rules, the embedding model also beats bag-of-words in cross-validation (64.2 % against 50.3 %).

The embedding model is not deployed. It needs about 1.2 GB of memory with PyTorch, against the 512 MB of the free hosting plan, and its 458 MB of weights would need converting to a quantised ONNX model (about 112 MB at int8, by parameter count) and re-evaluating before it could run in the Node server. Agent label corrections can already be folded into training with `python ml/train.py --corrections <csv>`, which keeps the test and challenge sets untouched and does not replace the deployed model unless `--export` is given.

These findings change the conclusion about the classifier. The earlier synthetic-data scores overstate what the deployed model learned; a semantic model generalises much better to new wording on this data. Whether that holds on real customer messages remains untested.

**Deployment attempt.** The semantic model was then built into the Node server behind a setting, `CLASSIFIER=embedding`, using the int8 ONNX file that the model's own Hugging Face repository publishes, pinned to one revision and checked by SHA-256. Node and Python agree to within 1e-7 on 60 parity texts. Two gates were fixed before measuring. The accuracy gate required the policy to stay within 2 points of the full model on the test set and within 3 points on the challenge set; the int8 version passed the first (78.17 %) and missed the second by 0.04 points (59.96 % against 60.00 %). The memory gate required peak memory of at most 400 MB; the server used about 600 MB with the model loaded, against the 512 MB of the free hosting plan, mostly because the JavaScript tokenizer alone added about 268 MB. **The model is therefore not deployed**: the live server keeps the TF-IDF model, and the semantic model can be switched on with one setting on a host with about 1 GB of memory. It also costs latency (classification 8.4 ms per message instead of 0.06 ms), which is acceptable at the volumes in this project. Details are in `ml/reports/embedding_deploy.md`.

### 6.6 Defects Found and Fixed

#### 6.6.1 During the developer's own testing

The developer's own testing found three defects. Each was fixed, and the security fixes are covered by automated tests.

| # | Found by | Defect | Fix |
| --- | --- | --- | --- |
| 1 | Security pass | Responses had no defensive HTTP headers, and API responses carrying customer messages could be cached by browsers on shared computers | Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on API responses; now tested |
| 2 | Security pass | Search treated `%` and `_` as SQL `ILIKE` wildcards, so searching for "%" matched every chat | They, and the backslash escape character, are now escaped and matched as literal characters (`escapeLike`); now tested |
| 3 | Manual end-to-end walkthrough | After a customer's 24-hour reply window had closed, pressing `1` still inserted a saved reply into the locked reply box | The shortcut now does nothing when the window is closed |

The browser console also showed a few HTTP 502 responses during the walkthrough. The likely cause is the development API restarting automatically after a code change, and the dashboard recovered at the next refresh. The responses could not be reproduced, so this cause is a likely explanation rather than a proven one, and the item is recorded as observed rather than fixed.

The manual walkthrough, done in demo mode, covered: moving from the front page to the dashboard and back; opening overdue chats from the overview card; the keyboard reply flow (`j` to open the next chat, `1` to insert a saved reply with the `[price]` placeholder selected, Ctrl+Enter to send); resolving a chat and undoing the resolve; correcting a message type; search and the type filter; new simulated messages appearing within one refresh (3 seconds or less); reminders, notes and order numbers in the details panel; the "also viewing" warning when a second agent opens the same chat; bulk assignment; and light theme, dark theme and phone width. All flows worked after defect 3 was fixed.

#### 6.6.2 Pre-submission code review

Before submission, the code was reviewed with AI assistance: six AI review agents each covered one area (server logic, dashboard, security, deployment, machine-learning pipeline and documentation). Every reported defect was then given to three further AI agents instructed to disprove it. A defect was kept only if at least two of the three confirmed it. This process confirmed 26 defects and rejected 5. All 26 were fixed, most with a regression test (`review-fixes.test.js`, `demo.test.js` and the Python tests). `docs/EVALUATION.md` (section 6a) lists all of them. The most important were:

- **High:** with `DEMO_SEED` set together with real-customer settings, a restart could delete all real conversations. The server now refuses to start when `DEMO_SEED` is combined with `AUTH=on` or `SENDER=instagram`.
- **High:** complaints lost URGENT priority when a low-confidence model prediction (just above the 0.3 threshold) overrode a complaint keyword (Section 6.5).
- **High:** the hosted demo could stay stale, with closed reply windows, if anyone had replied recently. The demo inbox is now reloaded when it was loaded more than six hours ago, with an hourly check.
- **High:** if the server was unreachable on first load, the dashboard assumed that no login was needed and never showed the login screen. It now shows "Connecting…" and retries.
- **Medium:** a late or retried customer message that had already been answered reopened the chat; chats started by the business recorded negative first-reply times; login throttling could be bypassed with parallel guesses; CSV exports could run spreadsheet formulas written by a customer; keyword rules matched differently in Python and Node.js on some text; the anonymiser missed some phone-number and UPI formats; several dashboard state problems; and `train.py --real` measured the threshold-only model instead of the deployed policy.
- **Low:** eight smaller issues, including keyboard handling in dialogs and a wrong feature description in the machine-learning report.

This review reduces the risk of defects that the developer's own tests missed. It is not a formal security audit or penetration test.

### 6.7 Threats to Validity

The results above should be read with the following limitations in mind.

**Internal validity.**

- The developer wrote both the software and its tests. Tests show that the software matches the developer's understanding of the requirements, which may itself be wrong.
- The classifier's keyword baseline, the rule features in `hybrid` and `word_hybrid`, and the complaint-first server policy are leaked, as explained above.
- The pre-submission code review found 26 defects that the automated tests had not caught. All are fixed, but this shows that the test suite alone did not cover every important case.

**Construct validity.**

- Line coverage, throughput and offline macro-F1 are stand-ins for the outcome that matters: whether customers of small businesses selling through Instagram get answered faster and more reliably. None of these numbers measures that outcome directly.
- No usability study has been run. A System Usability Scale (SUS) questionnaire \[5\] with three to five participants doing fixed tasks is planned, but no SUS score exists yet.
- Accessibility was checked by hand only, not against WCAG.
- There are no automated UI tests. The interface was tested only by the manual walkthrough.

**External validity.**

- **All data is synthetic.** Synthetic messages are cleaner and more regular than real DMs. Real DMs mix languages, spelling, emoji and context in ways the templates may not capture.
- **The Instagram API has not been tested live.** Webhooks and the Send API were tested against fakes built from the documentation \[6\], not against Meta's servers. `docs/INSTAGRAM_SETUP.md` describes the steps to run that test with a test account.
- **There has been no pilot with a real shop.** The planned evaluation is one week before and one week after deployment with one seller. It would compare median reply time, the percentage of messages answered on time, customers never answered and saved-reply use, all of which the report CSV already exports.
- Real-message classifier accuracy is unknown. The planned route is to collect consented messages, anonymise them with `ml/anonymize.py`, have two people label them, check their agreement with Cohen's kappa \[3\] (interpreted using Landis and Koch \[4\]), and retrain with `train.py --real`.

**Conclusion validity and environment.**

- Load and latency figures come from two runs on one Windows laptop with an embedded database and one server process, and they differed noticeably between runs (about 103 and 180 events per second). The hosted demonstration runs on a free web service with a free PostgreSQL database, because the embedded PGlite needed more than the free plan's 512 MB of memory. Its performance was not measured and may differ.
- Login throttling and the "also viewing" presence data are held in process memory. Their tested behaviour holds only while one server instance is running.

In summary, the evidence supports three claims: the system processes webhook traffic correctly and idempotently at volumes well above the stated requirement, it resists the specific security attacks tested, and the classifier pipeline is reproducible. All 26 defects confirmed by the pre-submission code review have been fixed. The evidence does not yet support any claim about real-world classification accuracy, live Instagram behaviour, or effect on reply times for a real business. Closing these gaps is the main future work.

## Chapter 7: Results and Discussion

### 7.1 Delivered System Walkthrough

The delivered system is a single web application. An Express \[10\] API and a React \[9\] dashboard are served from one Node.js process. The data is stored in PostgreSQL \[7\]: PGlite \[8\] runs locally, and a hosted PostgreSQL database is used in the public deployment. The public demonstration runs at https://dm-manager-pfwi.onrender.com, with the dashboard at `/app`. The demonstration uses only synthetic conversations produced by the project's simulator, so every count visible on its screens is generated demo data and not a measured result. The demonstration inbox is reloaded at startup and by an hourly check whenever it was loaded more than 6 hours ago, so its reply windows and waiting times stay realistic. The source code is published at https://github.com/deepanshi-code/DM\_Manager.

#### 7.1.1 Front Page

The root URL serves an introductory page. It states the problem: at around 500 direct messages a day, some customers are forgotten. It then summarises the features, describes the three-step workflow from incoming DM to answered conversation, and links to the dashboard. The logo in the dashboard's side rail links back to this page.

![Front page of the live demo](screenshots/01-front-page.png)

**Figure 7.1.** Front page of the deployed application.

#### 7.1.2 Overview

When no conversation is open, the dashboard shows an Overview screen with these elements:

- a headline giving the number of customers waiting for a reply;
- indicator cards for "Waiting for a reply" (with a sparkline of customer messages per hour over the last 12 hours), "Overdue" (with the longest current wait), "Urgent" and "Median reply time" (shown against the configured target);
- a "Replies on time" ring showing the share of replies sent within the target;
- a breakdown of waiting conversations by message type, where each row opens a filtered inbox;
- a per-agent "Team" summary and a "Next up" list.

A "Report" button downloads a CSV file with one row per conversation, containing reply-time measures but no message text.

![Overview screen with reply-time metrics](screenshots/02-overview.png)

**Figure 7.2.** Overview screen with the inbox on the left (generated demo data).

#### 7.1.3 Inbox

The inbox is ordered by overdue status first (except LOW-priority, likely-spam chats, which stay flagged but do not jump the queue), then by priority (URGENT, NORMAL, LOW), then by waiting time with the longest wait first (`server/src/services/conversations.js`). This reverses the newest-first ordering of the native Instagram inbox. The main views are "To reply", "Urgent" and "Overdue". A "More" menu gives access to "Assigned to me", "Follow-ups due", "All chats" and the lifecycle states (New, Open, Waiting on customer, Resolved). Each row shows one waiting time, which turns red and gains a clock icon when overdue, together with Urgent, Chasing and message-type tags. The list refreshes every 3 seconds by polling. The layout adapts to phone width, showing the list and the conversation one at a time.

![Mobile inbox](screenshots/05-mobile-inbox.png)

![Mobile conversation view](screenshots/06-mobile-conversation.png)

**Figure 7.3.** The inbox and an open conversation at phone width.

#### 7.1.4 Conversation and Saved Replies

Opening a conversation shows the message thread. Each customer message carries its predicted type, and an agent can correct that type from the message bubble. Above the reply box, up to three saved replies matched to the conversation's type are suggested, and the keys 1 to 3 insert them. The `{name}` placeholder is replaced with the customer's handle, and the first `[placeholder]` is selected so the agent can type over it. Ctrl+Enter sends the reply, and by default the next conversation then opens automatically (this can be turned off under the reply box, and the setting is remembered). The 24-hour messaging window is enforced: once it has closed, the reply box is locked. Resolving a conversation (key `e`) offers an Undo, which restores the reply timer and flags. A failed delivery shows a "Try again" link. The address bar tracks the open conversation, so a link of the form `/app?c=<id>` can be shared with a colleague and opens that conversation directly. Saved replies are managed from a separate panel.

![Saved reply inserted into the reply box](screenshots/04-conversation-saved-reply.png)

**Figure 7.4.** A price question with the matching saved replies suggested above the reply box.

#### 7.1.5 Details Panel

The details panel (Figure 5.1) collects context for the team in one place:

- follow-up reminders (in 1 hour, in 4 hours, tomorrow at 10:00, in 3 days, or a custom time);
- internal team notes, which are never sent to the customer;
- customer facts: first seen, message and reply counts, current wait, and order numbers detected in the customer's messages;
- an activity timeline built from the `status_events` audit log.

The conversation header shows an "also viewing" warning when another agent has opened the same chat within the last 15 seconds.

#### 7.1.6 Bulk Actions

Agents can select rows with a checkbox or the `x` key. A bulk bar then offers Assign or Unassign, "Spam" (label as spam and resolve) and Resolve. Spam labels are stored as human corrections, so they can later be used as training data. A failure on one selected conversation does not stop the action on the others.

#### 7.1.7 Login

With `AUTH=on`, agents sign in with a name and password. Accounts are created from the command line (`npm run agent -- add <name>`). Passwords are stored as salted scrypt hashes. The session is held in an `HttpOnly`, `SameSite=Lax` cookie, and only the token's SHA-256 hash is stored. After five failed attempts for a name from one address within 15 minutes (or 20 failed attempts from one address for any name), further attempts are blocked. The public demonstration runs with `AUTH=off`, because it holds only synthetic data. In that mode a "pick who you are" menu replaces login. The server refuses to start with `AUTH=off` when the real Instagram sender is configured, and it refuses the demonstration setting `DEMO_SEED` (which deletes and reloads all conversations) together with `AUTH=on` or `SENDER=instagram`, so demo mode cannot wipe real customer data.

### 7.2 Achievement of Objectives

The table below assesses each objective against evidence in the repository. A status of "met" means the objective is implemented and verified by tests or by the documented walkthrough. It does not mean that the outcome has been shown with real businesses.

| Objective | How it was addressed | Evidence | Status |
| --- | --- | --- | --- |
| Ensure no conversation can be forgotten | Lifecycle states (NEW, OPEN, WAITING\_ON\_CUSTOMER, RESOLVED); a `needs_reply_since` timer; an overdue flag kept separate from status; inbox ordered overdue-first, then longest-waiting | 108/108 server tests and 24/24 browser tests pass (94.0% line coverage); load-test check "no unanswered chat hidden from To reply": 0 hidden; Undo test; regression tests for late or retried messages that had already been answered | Met (on synthetic data) |
| Handle high message volume correctly | Idempotent webhook ingestion (`UNIQUE` message id, `ON CONFLICT DO NOTHING`); one conversation per customer; echoes stored once | Load test (all 6 correctness checks pass): 4,672/4,672 unique DMs and 828/828 echoes stored once, 0 duplicates, 1,951/1,951 one conversation per customer; 180 events/s with p95 latency 139 ms in the latest run (103 events/s, p95 227 ms in an earlier run); inbox read in 18 ms (earlier 28 ms) with about 2,000 chats | Met (single laptop, single process) |
| Classify DMs by type and prioritise urgent ones | TF-IDF and logistic regression model trained with scikit-learn \[1\], run in Node with a parity test; complaint-keyword override; keyword-rule fallback; "chasing" context rule; agent corrections stored alongside predictions | Server policy: 79.2% accuracy, 78.1% macro-F1 and 54.1% complaint recall on a template-grouped synthetic test set of 380 rows (leaked and optimistic, see Section 7.3.1); parity test below 1e-4 | Partly met: complaint recall is only about half, and no real data has been used |
| Reply faster to repeated questions | Type-matched saved replies with keyboard insertion; usage and edit tracking; overdue and urgent alerts | `phase3.test.js`; browser walkthrough of the saved-reply flow; `/api/stats` template metrics | Partly met: implemented, but reply-time improvement has not been measured with real agents |
| Connect to real Instagram | Send API client, echo handling for replies typed in the Instagram app, username lookup, webhook signature verification \[6\] | `phase4.test.js` and `http.test.js`, run against fakes that follow Meta's documented format | Not yet: code complete, but not tested against Meta |
| Secure multi-agent access | Agent login, session-based attribution, throttling, security headers, JSON-only writes, input handling (see OWASP Top 10 \[11\]) | Security checks in docs/EVALUATION.md §5; AI-assisted code review (§6a) security findings fixed, including login-throttling bypass and CSV formula injection; `npm audit`: 0 known vulnerabilities | Met for one server process |
| Make the outcome measurable | Median reply time, share within SLA, median first-response time, per-conversation report CSV | Metrics implemented and visible in Overview and `/api/report.csv` | Partly met: tools exist, but no before/after pilot has been run |

### 7.3 Discussion of Classifier Results

#### 7.3.1 Summary of Results

All classifier results come from synthetic data: 957 training rows and 380 test rows. The split is by template, so the test phrasings are never seen in training.

| Approach | Accuracy | Macro-F1 | Coverage | Complaint recall |
| --- | --- | --- | --- | --- |
| Keyword rules (leaked) | 76.6% | 79.0% | 87.4% | 54.1% |
| Model `word_hybrid`, always answers (leaked) | 75.3% | 73.3% | 100.0% | 21.6% |
| Model `word_hybrid`, threshold 0.3 (leaked) | 66.8% | 72.7% | 77.6% | 21.6% |
| Earlier server policy (model if confident, then rules, then model guess) (leaked) | 76.1% | 73.9% | 100.0% | 21.6% |
| Current server policy (complaint keyword, then model if confident, then rules, then model guess) (leaked) | 79.2% | 78.1% | 100.0% | 54.1% |

The current server policy was introduced after the pre-submission code review (Section 7.3.3). The same decision rule is implemented in the Node server and in `ml/train.py`, so the generated report measures the policy the server actually runs.

The feature set and regularisation constant were chosen by grouped 5-fold cross-validation on the training set. The chosen `word_hybrid` features (word unigrams and bigrams plus keyword-rule match features; no character n-grams) reached 79.0% cross-validated macro-F1. The alternatives scored 57.4% (`hybrid`) and 50.3% (`ngram`). The selected model has 875 features (minimum document frequency 2). The model uses logistic regression with balanced class weights (`ml/train.py`). The confidence threshold of 0.3 is the lowest value whose cross-validated precision on the training data is at least 90%, and it gives 91.1% precision at 73.8% coverage on training predictions. These choices follow standard practice for text classification with linear models \[2\], \[12\].

The keyword baseline looks competitive, but it cannot be taken at face value. The rules were written by someone who had seen every template, including the test templates. The rule baseline, and any approach that uses the rules, is therefore leaked and optimistic on this test set. This includes the `word_hybrid` model itself, because it takes keyword-rule hits as input features. Its test scores (75.3% and 66.8% accuracy) and both server policies' scores (76.1% and 79.2%) are therefore also leaked and optimistic, as the warning in `ml/reports/phase2_evaluation.md` states. Of the reported scores, only the `ngram` model's grouped cross-validation estimate is free of this leakage.

#### 7.3.2 Complaint Recall

Complaint recall is the most important weakness. A missed complaint is the costliest error for a seller, because it is the conversation most likely to escalate. With the threshold applied, the model has 100% precision on complaints but only 21.6% recall: 8 of 37 test complaints were detected. Of the rest, 17 were sent to "unclassified", 7 were predicted as `order_status`, 4 as `size` and 1 as `availability`.

The confident-mistakes table explains the pattern. Messages such as "you sent the wrong size and nobody is replying" (predicted `size`, confidence 0.44) and "item missing from my parcel" (predicted `order_status`, confidence 0.40) share topical words with routine enquiries. A bag-of-words model gives those words strong weight.

Because these wrong predictions are above the 0.3 threshold, the earlier server policy accepted them and never consulted the keyword rules, even though the rules alone reach 54.1% complaint recall. The earlier policy's complaint recall (21.6%) therefore equalled the model's own and not the rules'. The current policy checks the complaint keyword rule before the model, so a matching complaint keyword always wins. This raised the policy's complaint recall to 54.1%, the same as the rules, while accuracy and macro-F1 also rose (to 79.2% and 78.1%). Complaint recall is still only about half, so complaints remain the weakest class, and the 54.1% inherits the leakage of the rules.

A similar weakness appears for `follow_up` messages such as "hello??", which the model labels as `greeting`. The context rule partly offsets this: a greeting or follow-up that arrives while an earlier message is unanswered marks the customer as "chasing", and the conversation becomes URGENT. Another safeguard is that an unclassified or misclassified conversation is never hidden. It still accumulates waiting time and becomes overdue.

Further remedies are possible, and none has been evaluated yet:

- a class-specific lower threshold for complaints, or broader complaint keywords (which would need a test set the rule author has not seen);
- cost-sensitive weighting that favours complaints beyond the balanced class weights already used, for example raising priority whenever P(complaint) is above a low threshold tuned on real data, as suggested in `ml/README.md`;
- most importantly, training and testing on real, anonymised messages.

The repository includes tools for that last step: an anonymiser, a two-annotator agreement script based on Cohen's kappa \[3\], interpreted with the Landis and Koch scale \[4\], and a `--real` training mode. These tools have not yet been run on real data.

#### 7.3.3 AI-Assisted Code Review

Before submission, the code was given an AI-assisted review. Six AI review agents each examined one area (server logic, dashboard, security, deployment, machine-learning pipeline and documentation). Every reported defect was then given to three further AI agents instructed to disprove it, and only defects confirmed by at least two of them were kept; the developer verified each before fixing it. Because the reviewers were AI agents, not independent human experts, the review complements but does not replace human code review. Twenty-six defects were confirmed and five were refuted. All 26 have been fixed, most with a regression test (docs/EVALUATION.md §6a). The four high-severity defects were: demo mode could delete real data if `DEMO_SEED` was combined with real-customer settings; complaints lost URGENT priority when a low-confidence model overrode a complaint keyword (Section 7.3.2); the hosted demonstration could stay stale with closed reply windows; and the dashboard silently skipped the login screen if the server was unreachable on first load. Medium-severity fixes included late or retried messages reopening answered chats, negative first-reply times in the report, a login-throttling bypass, spreadsheet formula injection in CSV exports, and differences between the Python and Node keyword rules on Hindi and accented text. The review shows that the earlier test suite, although extensive, had missed real defects; it does not show that no defects remain.

### 7.4 Limitations

- **Synthetic data only.** Every classifier score and every dashboard number in the demonstration comes from generated data. Synthetic messages are cleaner than real DMs, and the keyword baseline and the `word_hybrid` model (which uses rule hits as features) are leaked. No claim about real-world accuracy can be made.
- **No live Meta test.** The Instagram send API, echo handling and username lookup have been tested only against fakes that follow Meta's documented formats \[6\]. No message has been exchanged with Instagram itself. Meta App Review, which is needed to use other businesses' accounts, has not been started. Long-lived access tokens must also be refreshed by hand.
- **No pilot or user study.** The tool has not been used by a business selling through Instagram, so its main claim, that customers get answered sooner, is untested. No usability study has been run (the SUS questionnaire \[5\] is the planned instrument), and there has been no formal accessibility audit and no automated UI testing.
- **Single process.** Login throttling and the "also viewing" presence data are kept in memory. They reset on restart and are not shared between server instances. Webhooks are processed inline, without a queue. In the extreme-burst load test (500 simultaneous connections), the operating system refused 234 connections, and those messages were stored only after re-delivery. The dashboard uses 3-second polling rather than push updates. Only text is handled; attachments are stored as `[attachment]`.
- **Free hosting constraints.** The public demonstration runs on a free plan with 512 MB of memory. The embedded PGlite database needed more than that, which is why the demonstration uses a free hosted PostgreSQL database instead and caps the JavaScript heap at 192 MB. Free instances sleep after a period without visitors, and the first request afterwards takes about a minute. Free databases have had a time limit, so the demonstration database may need to be recreated. The demonstration inbox is reloaded when it is more than 6 hours old, so any changes visitors make are temporary. The demonstration runs with `AUTH=off` and a simulated sender, so it does not show login or real delivery.
- **Operational gaps.** Agent accounts can be managed only from the command line. If a business also uses Instagram's own automated replies, their echoes would count as replies and clear the reply timer.

Overall, the system is a working, well-tested prototype of the workflow it set out to provide. The evidence that it improves customer response times for small businesses selling through Instagram is still missing, because that requires real data, a live Meta integration and a pilot.

## Chapter 8: Conclusion and Future Work

### 8.1 Conclusion

This project set out to address a recurring operational problem for small businesses selling through Instagram: when a shop receives a large volume of direct messages (the problem statement in this project assumes 500 or more per day), some customers are never answered, some are answered late, and follow-ups are forgotten. The native Instagram inbox lists conversations by most recent message, so older unanswered conversations move out of sight as new ones arrive. DM Manager reverses this order. Every conversation carries a lifecycle status (NEW, OPEN, WAITING\_ON\_CUSTOMER, RESOLVED) and a reply timer derived from a single column, `needs_reply_since`. The inbox shows overdue conversations first (except low-priority ones), then orders them by priority and by how long the customer has waited.

The work was delivered in four phases. Phase 1 built the inbox, the lifecycle state machine, overdue detection and the metrics. Phase 2 added intent classification. A TF-IDF and logistic regression model is trained in Python with scikit-learn \[1\] and runs in Node.js from an exported `model.json`, and a parity test keeps the two implementations within 0.0001 of each other. Context rules mark customers who are "chasing" a reply. Phase 3 added saved replies suggested by message type and overdue alerts. Phase 4 added the code for sending replies through Meta's messaging API \[6\], handling echo webhooks for replies typed in the Instagram app, looking up usernames, and agent login.

The evaluation recorded in `docs/EVALUATION.md` supports the following conclusions about the system as built:

- All 108 automated server tests, all 17 Python tests and all 24 automated browser tests pass, and the accessibility audit finds no violations in nine states. Coverage is 94.0 % of lines, 87.2 % of branches and 89.6 % of functions.
- In the load test (5,498 webhook events from 1,500 customers), all six correctness checks passed: every unique message was stored exactly once, no duplicates were created, and no unanswered conversation was hidden from the "To reply" view. Under steady load (20 concurrent deliveries, one laptop) the latest run processed about 180 events per second with a 95th-percentile latency of 139 ms; an earlier run on the same laptop reached about 103 events per second (p95 227 ms). Speed varies between runs on a laptop, but both figures are far above the rate implied by 500 messages a day.
- The security checks found no open issues after two fixes: security headers were added, and `%` and `_` are now escaped in search. The checks (signature, login, cross-site, injection, header and dependency checks) cover several risk categories also listed in the OWASP Top 10 \[11\].
- An AI-assisted pre-submission code review (six review areas, with each reported defect re-checked by three further AI agents) confirmed 26 defects, including a demo-mode setting that could wipe real data and a classification policy that let a low-confidence model override a complaint keyword. All 26 were fixed, most with a regression test.
- On a synthetic, template-grouped test set of 380 rows, the corrected server policy (complaint keyword first, then the model if confident, then the other rules, then the model's guess) reached 79.2 % accuracy and 78.1 % macro-F1, with complaint recall of 54.1 %. Before the fix the same policy scored 76.1 %, 73.9 % and 21.6 %. The keyword baseline scored 76.6 % accuracy, 79.0 % macro-F1 and 54.1 % complaint recall, but it is leaked because its rules were written after seeing all templates.

These results show that the core idea of the project works on synthetic data: no conversation is silently lost, and the inbox ordering puts the longest-waiting customers first. A public demonstration runs on a free hosted web service with a free managed PostgreSQL database, using a synthetic inbox that is reloaded when it was loaded more than six hours earlier; the server refuses to load this demo data when login or real Instagram sending is enabled.

The results do not show that the tool helps a real business. All data used so far is synthetic. The Instagram integration has been tested only against fakes that follow Meta's documented format, and no pilot with a real shop has taken place. The classifier figures compare approaches; they are not estimates of real-world accuracy. Complaint recall, although improved, is still only about one half, and it remains the most serious known weakness, because a missed complaint is the costliest error.

### 8.2 Future Work

The first items below close the gaps listed under "Not yet evaluated" in `docs/EVALUATION.md`. The later items address the "Known limitations" in `README.md` (inline webhook processing, polling, in-memory state, manual token refresh and command-line agent management). The final item, LLM-drafted replies, is this report's own proposal.

Ready-to-run instruments now exist for the two human studies. `docs/validation/` holds a 12-question seller survey, an interview guide and a summary script, with the thresholds that would count as evidence that the problem is common fixed in advance; it is meant for sellers other than the one who first described the problem. `docs/usability/` holds a facilitator script, seven timed tasks, the SUS questionnaire and a scoring script. Both are also available as a hosted form that stores anonymous answers for scoring. Neither study has been run yet.

The most promising technical step for the classifier is to run the semantic model evaluated in Section 6.5.7 in production. It is already built into the server behind CLASSIFIER=embedding and passes its parity tests, but it did not fit the 512 MB free hosting plan; running it needs a host with about 1 GB of memory, or a lighter tokenizer and model.

#### 8.2.1 Real-data evaluation and retraining with an agreement study

The repository already includes part of the tooling for this step. `ml/anonymize.py` is a first pass that masks phone numbers, emails, UPI IDs, handles, order IDs and names, and flags rows that still need manual review. `ml/agreement.py` creates a labelling sheet and reports percentage agreement and Cohen's kappa \[3\]. `train.py --real` evaluates the keyword rules, the trained model and the same classification policy the server runs on a real, labelled CSV. The planned procedure is:

1. Collect consented messages from a participating seller and anonymise them.
2. Have two people label the same sample independently.
3. Report kappa, interpreted with the commonly used Landis and Koch scale \[4\], before treating the labels as ground truth.
4. Run `train.py --real` to obtain per-class results on real data, especially complaint recall. Retraining on real data needs `train.py` to be extended so that real rows are included in training, with a held-out real test split kept separate.

Agent corrections made in the dashboard (exported through `/api/labels.csv?corrected=1`) provide a further source of labels. A cost-aware rule that raises priority whenever the predicted probability of a complaint passes a low threshold, tuned on real data, should also be tested. Multilingual sentence embeddings are a possible alternative to the current features \[12\].

#### 8.2.2 Live Instagram test and App Review

`docs/INSTAGRAM_SETUP.md` describes how to set up a Meta developer app with test accounts added as Instagram testers. The live test should confirm that webhook verification, signature checking, sending replies, echo handling and username lookup behave as the documentation \[6\] describes, and the result should be recorded either way. To use the tool with real customers, the app must pass Meta's App Review for the messaging permission. This requires a screencast and a privacy policy, and may require business verification.

#### 8.2.3 Pilot with before/after metrics

The main question is whether customers get answered faster. The planned design is one week of baseline measurement and one week of using DM Manager with a single seller, comparing metrics the system already records in the report CSV:

- median reply time
- share of replies sent within the SLA
- number of customers never answered
- use of saved replies

A single shop over two weeks can show a direction of effect, not a general result. Confounders such as seasonal message volume should be reported alongside the numbers.

#### 8.2.4 Usability study with SUS

Three to five people should complete fixed tasks, each timed, followed by the System Usability Scale questionnaire \[5\]. Suitable tasks are replying with a saved reply, resolving and undoing, correcting a label, and setting a reminder. With this sample size, the results are best used to find usability problems, not to make statistical claims.

#### 8.2.5 Accessibility audit and automated UI tests

Keyboard use is now checked automatically for focus visibility and dialog focus. An automated audit against WCAG 2.1 \[13\] now reports no violations in nine states (Section 6.2.3); a screen-reader pass by a person and the unaudited states (login screen, menus) are still to do. Nine automated browser tests now cover the main dashboard flows (Section 6.2.2); they should be extended as the interface grows.

#### 8.2.6 Queue for webhook processing

Webhooks are currently processed inline. In the extreme-burst test, the operating system refused 234 of 500 simultaneous connections. This is attributed to the limit of one laptop and one process, not to the design, and nothing was lost: all messages were stored exactly once after re-delivery. Even so, a larger deployment should acknowledge each webhook immediately and process it in a worker through a queue. Polling every 3 seconds could also be replaced by Server-Sent Events or WebSockets.

#### 8.2.7 Multi-tenant operation

The current design serves one Instagram account and one server process. Login throttling and the "also viewing" indicator are held in memory, access tokens must be refreshed manually, and agent accounts are managed from the command line. Supporting several shops would require:

- moving in-memory state to the database or a shared store
- automated refresh of access tokens
- an administration screen in place of the command-line agent tool
- tenant isolation in the PostgreSQL schema \[7\]

#### 8.2.8 LLM-drafted replies with human approval

Saved replies are deliberately rule-based, so that the system cannot invent a price or a policy. A future extension could have a language model draft a reply from the conversation and the shop's saved replies, with an agent always reviewing, editing and approving the draft before it is sent. This should be evaluated with the measures already recorded for saved replies (edit rate, and median reply time with and without assistance), together with a check of drafts for invented facts.

## References

&#91;1\] F. Pedregosa et al., "Scikit-learn: Machine Learning in Python," *Journal of Machine Learning Research*, vol. 12, pp. 2825–2830, 2011.

&#91;2\] C. D. Manning, P. Raghavan and H. Schütze, *Introduction to Information Retrieval*. Cambridge University Press, 2008.

&#91;3\] J. Cohen, "A coefficient of agreement for nominal scales," *Educational and Psychological Measurement*, vol. 20, no. 1, pp. 37–46, 1960.

&#91;4\] J. R. Landis and G. G. Koch, "The measurement of observer agreement for categorical data," *Biometrics*, vol. 33, no. 1, pp. 159–174, 1977.

&#91;5\] J. Brooke, "SUS: A 'quick and dirty' usability scale," in *Usability Evaluation in Industry*, P. W. Jordan et al., Eds. London: Taylor & Francis, 1996, pp. 189–194.

&#91;6\] Meta for Developers, "Instagram Platform: Messaging." \[Online\]. Available: https://developers.facebook.com/docs/instagram-platform

&#91;7\] The PostgreSQL Global Development Group, "PostgreSQL Documentation." \[Online\]. Available: https://www.postgresql.org/docs/

&#91;8\] ElectricSQL, "PGlite." \[Online\]. Available: https://pglite.dev/

&#91;9\] Meta Open Source, "React." \[Online\]. Available: https://react.dev/

&#91;10\] OpenJS Foundation, "Express." \[Online\]. Available: https://expressjs.com/

&#91;11\] OWASP Foundation, "OWASP Top Ten." \[Online\]. Available: https://owasp.org/www-project-top-ten/

&#91;12\] D. Jurafsky and J. H. Martin, *Speech and Language Processing*, 3rd ed. draft. \[Online\]. Available: https://web.stanford.edu/\~jurafsky/slp3/

&#91;13\] W3C, "Web Content Accessibility Guidelines (WCAG) 2.1," W3C Recommendation, 2018. \[Online\]. Available: https://www.w3.org/TR/WCAG21/

&#91;14\] Instagram Help Centre, "About professional features in Instagram Direct professional inbox." \[Online\]. Available: https://help.instagram.com/1264898753662278 (Accessed: 2 Dec. 2026)

&#91;15\] Meta Business Help Centre, "About Inbox in Meta Business Suite." \[Online\]. Available: https://www.facebook.com/business/help/294426838452244 (Accessed: 2 Dec. 2026)

&#91;16\] Meta Business Help Centre, "About Inbox automations in Meta Business Suite." \[Online\]. Available: https://www.facebook.com/business/help/395965998733706 (Accessed: 2 Dec. 2026)

&#91;17\] Meta Business Help Centre, "Assign Conversations in Inbox on Meta Business Suite Desktop." \[Online\]. Available: https://www.facebook.com/business/help/1200925110276123 (Accessed: 2 Dec. 2026)

&#91;18\] Zendesk Help, "Adding and configuring the Instagram Direct channel." \[Online\]. Available: https://support.zendesk.com/hc/en-us/articles/4408835013018-Adding-and-configuring-Instagram-Direct (Accessed: 2 Dec. 2026)

&#91;19\] Zendesk Help, "About SLA policies and how they work." \[Online\]. Available: https://support.zendesk.com/hc/en-us/articles/5600997516058-About-SLA-policies-and-how-they-work (Accessed: 2 Dec. 2026)

&#91;20\] Government of India, *The Digital Personal Data Protection Act, 2023* (No. 22 of 2023).

&#91;21\] Meta Business Help Centre, "About Inbox suggestions in Meta Business Suite." \[Online\]. Available: https://www.facebook.com/business/help/991413128263758 (Accessed: 2 Dec. 2026)

*Online sources should be re-checked and dated ("Accessed: …") before final submission.*

## Appendices

### Appendix A: Installation and Running Guide

This appendix lists the steps needed to install and run DM Manager on a local machine. All commands are taken from the repository `README.md` and the root `package.json`, and are run from the repository root.

#### A.1 Prerequisites

| Requirement | Detail |
| --- | --- |
| Node.js | Version 20 or later (`"engines": { "node": ">=20" }`). The project was built on Node.js 24. |
| Database | None needs to be installed. By default the server uses PGlite \[8\], which is PostgreSQL compiled to WebAssembly and runs inside the Node.js process. A separate PostgreSQL server \[7\] can be used by setting `DATABASE_URL`. |
| Python (optional) | Version 3.11 or later, needed only to retrain the intent classifier. The trained model is already in the repository at `server/src/classifier/model.json`. |

#### A.2 Installing and starting the application

```bash
npm install                      # installs server + client (npm workspaces)
cp server/.env.example server/.env
npm run dev:server               # API on http://localhost:4000
npm run dev:client               # front page http://localhost:5173, dashboard /app  (second terminal)
npm run simulate                 # replay synthetic DMs (third terminal)
```

The Express \[10\] API server and the React \[9\] development server run in separate terminals. The simulator, in a third terminal, sends synthetic Instagram-shaped webhook events to the server. No real customer data is used.

#### A.3 Creating an agent account

`server/.env.example` sets `AUTH=on`, so at least one agent account must exist before anyone can sign in. With the embedded PGlite database only one process can open the database folder at a time, so the API server must be stopped while this command runs:

```bash
npm run agent -- add Asha        # prints a generated password once
```

| Command | Effect |
| --- | --- |
| `npm run agent -- add <name>` | Creates an account and prints a generated password once |
| `npm run agent -- reset <name>` | Sets a new generated password and signs the agent out of all sessions |
| `npm run agent -- disable <name>` | Blocks login; the agent's history and assignments are kept |
| `npm run agent -- enable <name>` | Allows login again |
| `npm run agent -- list` | Lists the accounts |

The password is generated by the script and not typed on the command line, so it does not appear in shell history. To choose a password, set `AGENT_PASSWORD` in the environment for that one command. For a local demonstration with simulated data only, `AUTH=off` turns login off and shows a "pick who you are" menu instead. The server refuses to start with `AUTH=off` when `SENDER=instagram`.

#### A.4 Tests, load test and demo data

```bash
npm test                         # 108 automated server tests
npm run test:ml                  # 17 Python tests for the ML data tools
npm run loadtest                 # 5,000+ DMs: nothing lost or duplicated, timings
npm run demo:reset               # fresh, realistic demo inbox (server stopped)
```

`docs/EVALUATION.md` reports 108 of 108 server tests passing (94.0 % line, 87.2 % branch and 89.6 % function coverage), 24 of 24 browser tests passing, 17 of 17 Python tests passing, and all 6 load-test checks passing over 5,498 webhook events from 1,500 customers. The load-test speed varies between runs on the same laptop: the latest run handled about 180 events per second (p95 139 ms) and an earlier run about 103 events per second (p95 227 ms). These tests include regression tests for the 26 defects found and fixed in the pre-submission code review.

#### A.5 Simulator options

| Command | What it shows |
| --- | --- |
| `npm run simulate -- --count 20 --interval 300` | A few DMs, sent quickly |
| `npm run simulate -- --burst` | Many DMs arriving at once |
| `npm run simulate -- --dup-rate 0.3` | Re-delivered webhooks, as Meta sends them; the server stores each message once |

With `SLA_SECONDS=120` in `server/.env`, unanswered chats become overdue after two minutes, which suits a demonstration. For real use, 3600 (one hour) or the business's own target is suggested.

#### A.6 Running the production build locally

```bash
npm run build
AUTH=off SERVE_CLIENT=true DEMO_SEED=true npm start      # then open http://localhost:4000
```

`DEMO_SEED=true` deletes all conversations and loads the synthetic demo inbox, so the server refuses to start when it is combined with `AUTH=on` or `SENDER=instagram`. The command above therefore sets `AUTH=off` explicitly; this is suitable for simulated data only.

#### A.7 Retraining the classifier (optional)

```bash
pip install -r ml/requirements.txt
python ml/generate_dataset.py     # synthetic data, split by template
python ml/train.py                # train + evaluate + export the model to the server
```

`train.py` writes the model file used by the server (`server/src/classifier/model.json`), a test fixture that checks the Python and JavaScript probabilities agree (`server/test/fixtures/classifier_parity.json`), and the evaluation report (`ml/reports/phase2_evaluation.md`). Training uses scikit-learn \[1\].

#### A.8 Troubleshooting

If the server fails with `PGlite failed to initialize properly`, the local database in `server/.data/` is damaged; this happens if the folder is copied while the server is running. Stop the server, move or delete `server/.data/`, and start again; the server creates a new database.

#### A.9 Hosted deployment (Render)

`render.yaml` describes a Render Blueprint with one free web service, which runs the API and serves the built dashboard, and one free PostgreSQL database. A separate PostgreSQL database is used because the embedded PGlite database needed more memory than the free plan's 512 MB. To deploy: sign in at render.com with GitHub, choose **New → Blueprint**, select the repository and click **Apply**. The build command is `npm ci && npm run build`, the start command is `cd server && node --max-old-space-size=192 src/index.js`, and the health check path is `/health`. Free instances sleep after about 15 minutes without visitors, and the first request after that takes about a minute to wake the service.

### Appendix B: User Guide for Agents

This guide is for agents who answer customer messages using the dashboard at `/app`.

#### B.1 Signing in

When `AUTH=on`, the agent signs in with the name and password created by an administrator using `npm run agent -- add <name>` (Appendix A.3). In demo mode (`AUTH=off`), which the public demo uses, the agent picks a name from a list and no password is needed.

#### B.2 Inbox views

To reply, Urgent and Overdue are tabs; the other views are in a "More" menu.

| View | Contents |
| --- | --- |
| To reply | Conversations with an unanswered customer message |
| Urgent | Unanswered conversations with URGENT priority (for example complaints, or customers chasing a reply) |
| Overdue | Conversations that have waited longer than the reply-time target |
| Assigned to me | Conversations assigned to the signed-in agent |
| Follow-ups due | Conversations whose follow-up reminder is due |
| All chats | Every conversation |
| New / Open / Waiting on customer / Resolved | Conversations filtered by lifecycle status |

The inbox shows overdue conversations first, then sorts by priority (URGENT, then NORMAL, then LOW), then by how long the customer has waited. Each row shows the waiting time (in red when overdue) and Overdue, Chasing and message-type tags.

#### B.3 Keyboard shortcuts

Pressing `?` in the dashboard shows the same list.

| Key(s) | Action |
| --- | --- |
| `j` / `↓` | Next conversation |
| `k` / `↑` | Previous conversation |
| `r` | Reply (focus the message box) |
| `1` / `2` / `3` | Insert a suggested saved reply |
| `Ctrl + Enter` | Send reply |
| `e` | Resolve conversation |
| `a` | Assign the chat to me |
| `n` | Write a team note |
| `x` | Select the chat for a bulk action |
| `/` | Search |
| `Esc` | Leave the text box, or close the conversation |
| `?` | Show or hide this list |

After a reply is sent or a chat is resolved, the next conversation opens automatically. This can be turned off under the reply box, and the setting is remembered.

#### B.4 Main tasks

**Replying to a customer**

1. Open a conversation from the **To reply** or **Overdue** view, or press `j` and `k` to move through the list.
2. Press `r` to focus the reply box.
3. Up to three saved replies, matched to the conversation's message type, appear above the reply box. Click one or press `1`–`3` to insert it. `{name}` is replaced with the customer's handle, and the first `[placeholder]` is selected so the agent can type over it.
4. Check and edit the text, then press `Ctrl + Enter` to send. Nothing is sent without the agent's action.
5. If delivery fails, the message is marked as failed and a "Try again" link puts the text back in the reply box. The conversation keeps its reply timer.

The dashboard shows how much of the 24-hour messaging window is left. The server refuses normal replies after the window closes (see \[6\] for Meta's current policy).

**Resolving a conversation.** Press `e` to resolve. An **Undo** option appears at the bottom of the screen. Undoing restores the reply timer, the overdue flag and the chasing flag.

**Sharing a conversation.** While a conversation is open, the browser address changes to `/app?c=<id>`. Sending this link to a teammate opens the same conversation for them.

**Correcting a message type.** Message types are set by the server's classification policy: a complaint keyword first, then the trained model if it is confident, then the keyword rules, and finally the model's best guess. If a message is labelled wrongly, the agent can change the label from the message bubble. The correction takes effect at once and is stored next to the original prediction, so model errors can still be measured and corrected rows can be exported as training data.

**Using the details panel.**

- **Follow-up reminders:** In 1 hour, In 4 hours, Tomorrow 10:00, In 3 days, or a custom time. When due, the conversation appears under **Follow-ups due**. The reminder clears when the customer writes, when someone replies, or when the chat is resolved.
- **Team notes:** press `n` or use the panel. Notes are never sent to the customer. With login on, only the author can delete a note.
- **Customer details:** first seen, message and reply counts, current wait, and order numbers found in the customer's messages (click to copy).
- **Activity timeline:** who opened, replied, resolved or set reminders, and when, taken from the audit log.

**Working as a team.**

- Press `a` to assign a chat to yourself; it appears under **Assigned to me**.
- An "also viewing" warning (an eye icon) appears when another agent has opened the same chat in the last 15 seconds.
- Press `x`, or tick a row's checkbox, to select chats. Several chats can then be resolved, assigned or marked as spam at once.

**Saved replies and alerts.**

- Saved replies are managed from the ⚡ button. A starter set is added on first start and should be edited to match the shop.
- The bell button turns on alerts when more chats become overdue or urgent: a desktop notification if the tab is in the background and the browser allows it, otherwise a message in the tab.

**Overview and report.** The **Overview** screen shows how many conversations need a reply, how many are overdue, the longest current wait, the median reply time and the share of replies sent within the target. **Report** downloads a CSV file (`GET /api/report.csv`) with one row per conversation and no message text.

### Appendix C: Environment Variables

The server reads its settings from environment variables, loaded from `server/.env` in local development. The table combines `server/.env.example`, the defaults in `server/src/config.js` and the values set for the hosted demo in `render.yaml`. A dash (—) means the variable is not set in that file.

| Variable | Purpose | Default (`config.js`) | `.env.example` | `render.yaml` |
| --- | --- | --- | --- | --- |
| `PORT` | HTTP port of the API server | 4000 | 4000 | — (set by platform) |
| `SLA_SECONDS` | Reply-time target; after this an unanswered chat is overdue | 3600 | 120 | 300 |
| `SCHEDULER_INTERVAL_SECONDS` | How often the scheduler checks for overdue chats | 15 | 10 | — |
| `REPLY_WINDOW_HOURS` | Messaging window after the customer's last message | 24 | 24 | — |
| `AUTH` | `on` requires agent login; `off` is demo mode | on | on | off |
| `SESSION_HOURS` | Login session length, in hours | 12 | 12 | — |
| `AGENTS` | Names offered in demo mode only | Asha,Rohan,Meera | Asha,Rohan,Meera | — |
| `TRUST_PROXY` | Set behind an HTTPS proxy so cookies get the Secure flag | empty | empty | 1 |
| `SENDER` | `simulated` or `instagram` (real Meta messaging API) | simulated | simulated | simulated |
| `SIM_SEND_FAIL_RATE` | Share of simulated sends that fail | 0 | 0 | — |
| `IG_VERIFY_TOKEN` | Token for Meta's webhook verification handshake | dev-verify-token | dev-verify-token | Generated randomly |
| `IG_APP_SECRET` | Secret for the `X-Hub-Signature-256` check; check off when empty | empty | empty | Generated randomly |
| `IG_ACCESS_TOKEN` | Long-lived Instagram access token (secret) | empty | empty | — |
| `IG_USER_ID` | Instagram user ID of the business account | me | me | — |
| `IG_API_VERSION` | Graph API version | v23.0 | v23.0 | — |
| `IG_GRAPH_HOST` | Graph API host | https://graph.instagram.com | same | — |
| `DATABASE_URL` | PostgreSQL connection string; empty means embedded PGlite | empty | commented example | From Render database |
| `PGLITE_DIR` | Folder for the embedded PGlite database | ./.data/pglite | — | — |
| `DEMO_SEED` | `true` loads the synthetic demo inbox at startup | false | — | true |
| `SERVE_CLIENT` | `true` makes the API server also serve the dashboard | false | — | true |
| `NODE_VERSION` | Node.js version used by the platform build | — | — | 24 |
| `AGENT_PASSWORD` | Used only by `npm run agent` to set a chosen password | — | — | — |

Notes:

- `SENDER=instagram` refuses to start unless `IG_APP_SECRET`, `IG_ACCESS_TOKEN` and `AUTH=on` are all set.
- `DEMO_SEED=true` deletes all conversations before loading the demo inbox, so the server refuses to start when it is combined with `AUTH=on` or `SENDER=instagram`.
- `render.yaml` generates random values for `IG_APP_SECRET` and `IG_VERIFY_TOKEN`, so nobody can post fake webhooks to the public demo.
- Secrets such as `IG_ACCESS_TOKEN` and `IG_APP_SECRET` belong only in `server/.env` or the hosting platform's settings, never in version control (see \[11\]).

### Appendix D: Project Links

| Resource | Link |
| --- | --- |
| Live demo (front page) | https://dm-manager-pfwi.onrender.com |
| Live demo (agent dashboard) | https://dm-manager-pfwi.onrender.com/app |
| Link to one conversation | `https://dm-manager-pfwi.onrender.com/app?c=<id>` |
| Source code repository | https://github.com/deepanshi-code/DM\_Manager |

Notes on the live demo:

- The hosted demo runs with `AUTH=off` and `SENDER=simulated`. It contains only synthetic data and does not connect to Instagram. Its overview figures show what the dashboard measures; they are not results.
- The demo runs on a free Render web service with a free Render PostgreSQL database. The service sleeps after about 15 minutes without visitors, and the first request after that takes about a minute.
- The synthetic demo inbox is reloaded when it was loaded more than 6 hours ago, checked at startup and every hour while the service is awake.

Further documentation in the repository:

| Document | Contents |
| --- | --- |
| `README.md` | Overview, run commands, architecture, design decisions, limitations and roadmap |
| `docs/EVALUATION.md` | Tests, coverage, load test, security checks, the code review (26 defects, all fixed), and what is not yet evaluated |
| `docs/DEMO.md` | Demonstration script |
| `docs/INSTAGRAM_SETUP.md` | Steps for connecting a Meta developer app and test account |
| `ml/README.md`, `ml/LABELS.md` | Classifier method, label definitions and retraining steps |
| `ml/reports/phase2_evaluation.md` | Full classifier evaluation on synthetic data |
