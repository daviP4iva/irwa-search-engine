# IRWA Project - Part 3

Everything is in IRWA_part3.ipynb, just run all the cells in order.

It uses the same libraries as part 2 (numpy, pandas, nltk), we did word2vec with numpy so no gensim needed. The word2vec training takes like 1-2 minutes.

It needs data/validation_labels.csv and our labels from part 2 (project_progress/part_2/own_relevance_labels.csv) for the evaluation.

Inside there is TF-IDF, BM25 and our own score (BM25 + title + rating + discount, and lower if out of stock) with a comparison between them, then word2vec + cosine with the top 20 for our 5 queries, and at the end the question about doc2vec and sentence embeddings.
