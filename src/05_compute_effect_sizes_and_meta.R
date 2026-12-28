#!/usr/bin/env Rscript
# Outcome-separated three-level REML meta-analysis with CR2 cluster-robust SEs.
#
# Usage:
#   Rscript src/05_compute_effect_sizes_and_meta.R \
#     [input_csv] [tables_dir] [figures_dir] [seed]
#
# Outputs (audited_outputs/tables/):
#   - study_characteristics_table.csv
#   - meta_summary_by_outcome.csv
#   - meta_regression_moderators.csv
#   - sensitivity_design_subgroups.csv
#   - publication_bias_and_sensitivity.csv
#   - leave_one_out_sensitivity.csv
# Outputs (audited_outputs/figures/, 300 DPI):
#   - fig2_forest_separated_outcomes.png
#   - fig3_guardrail_interaction.png
#   - fig4_contour_funnel.png

args <- commandArgs(trailingOnly = TRUE)
input_csv   <- if (length(args) >= 1) args[1] else "data/processed/analysis_dataset.csv"
tables_dir  <- if (length(args) >= 2) args[2] else "audited_outputs/tables"
figures_dir <- if (length(args) >= 3) args[3] else "audited_outputs/figures"
seed_val    <- if (length(args) >= 4) as.integer(args[4]) else 42L

set.seed(seed_val)

required_pkgs <- c("metafor", "clubSandwich")
missing_pkgs <- required_pkgs[!vapply(required_pkgs, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing_pkgs) > 0) {
  stop(
    sprintf(
      "Missing R package(s): %s. Install with: install.packages(c(%s))",
      paste(missing_pkgs, collapse = ", "),
      paste(sprintf('"%s"', missing_pkgs), collapse = ", ")
    ),
    call. = FALSE
  )
}

suppressPackageStartupMessages({
  library(metafor)
  library(clubSandwich)
})

dir.create(tables_dir, recursive = TRUE, showWarnings = FALSE)
dir.create(figures_dir, recursive = TRUE, showWarnings = FALSE)

if (!file.exists(input_csv)) {
  stop(sprintf("Input dataset not found: %s", input_csv), call. = FALSE)
}

df <- read.csv(input_csv, stringsAsFactors = FALSE, check.names = FALSE)
if (nrow(df) == 0) {
  stop("Input dataset is empty. Populate coded_studies.csv and merge macro data first.", call. = FALSE)
}

# Enforce retraction exclusion rule
if ("retraction_status" %in% names(df)) {
  df <- df[is.na(df$retraction_status) | tolower(trimws(df$retraction_status)) != "retracted", , drop = FALSE]
}

num_col <- function(name) {
  if (!name %in% names(df)) return(rep(NA_real_, nrow(df)))
  suppressWarnings(as.numeric(df[[name]]))
}

df$n_treatment  <- num_col("n_treatment")
df$m_treatment  <- num_col("m_treatment")
df$sd_treatment <- num_col("sd_treatment")
df$n_control    <- num_col("n_control")
df$m_control    <- num_col("m_control")
df$sd_control   <- num_col("sd_control")
df$alt_stat_value <- num_col("alt_stat_value")
df$delayed_days <- num_col("delayed_days")
df$guardrail_level <- suppressWarnings(as.integer(df$guardrail_level))
df$sdg_4_a_1_school_internet <- num_col("sdg_4_a_1_school_internet")
df$sdg_4_1_2_completion_rate <- num_col("sdg_4_1_2_completion_rate")
df$pisa_math_baseline <- num_col("pisa_math_baseline")
df$pisa_reading_baseline <- num_col("pisa_reading_baseline")
df$effect_id <- seq_len(nrow(df))

# Primary Hedges' g (small-sample bias corrected SMD) from M, SD, N
df$yi <- NA_real_
df$vi <- NA_real_
df$es_source <- NA_character_

has_msd <- !is.na(df$m_treatment) & !is.na(df$sd_treatment) & df$sd_treatment > 0 &
           !is.na(df$n_treatment) & df$n_treatment > 1 &
           !is.na(df$m_control)   & !is.na(df$sd_control)   & df$sd_control > 0 &
           !is.na(df$n_control)   & df$n_control > 1

if (any(has_msd)) {
  es_msd <- escalc(
    measure = "SMD",
    m1i = df$m_treatment[has_msd], sd1i = df$sd_treatment[has_msd], n1i = df$n_treatment[has_msd],
    m2i = df$m_control[has_msd],   sd2i = df$sd_control[has_msd],   n2i = df$n_control[has_msd],
    vtype = "LS"
  )
  df$yi[has_msd] <- as.numeric(es_msd$yi)
  df$vi[has_msd] <- as.numeric(es_msd$vi)
  df$es_source[has_msd] <- "M_SD_N"
}

# Fallback conversions for d, g, t, F when M/SD unavailable
hedges_j <- function(df_val) {
  1 - 3 / (4 * df_val - 1)
}

alt_idx <- which(!has_msd & !is.na(df$alt_stat_value) & !is.na(df$n_treatment) & !is.na(df$n_control) &
                 df$n_treatment > 1 & df$n_control > 1)
for (i in alt_idx) {
  n1 <- df$n_treatment[i]
  n2 <- df$n_control[i]
  df_val <- n1 + n2 - 2
  if (df_val <= 1) next
  stype <- tolower(trimws(as.character(df$alt_stat_type[i])))
  sval <- df$alt_stat_value[i]
  g_val <- NA_real_
  if (stype == "g") {
    g_val <- sval
  } else if (stype == "d") {
    g_val <- sval * hedges_j(df_val)
  } else if (stype == "t") {
    d_val <- sval * sqrt(1 / n1 + 1 / n2)
    g_val <- d_val * hedges_j(df_val)
  } else if (stype == "f" && sval >= 0) {
    d_val <- sqrt(sval * (1 / n1 + 1 / n2))
    g_val <- d_val * hedges_j(df_val)
  }
  if (!is.na(g_val)) {
    vi_val <- (n1 + n2) / (n1 * n2) + (g_val^2) / (2 * (n1 + n2))
    df$yi[i] <- g_val
    df$vi[i] <- vi_val
    df$es_source[i] <- paste0("alt_", stype)
  }
}

df <- df[!is.na(df$yi) & !is.na(df$vi) & df$vi > 0, , drop = FALSE]
if (nrow(df) == 0) {
  stop("No rows with computable Hedges' g and variance.", call. = FALSE)
}

# Export study characteristics table (exact computed yi, vi, es_source)
char_cols <- intersect(
  c("study_id", "doi", "first_author", "pub_year", "iso3_country_code",
    "study_design", "education_level", "subject_domain", "guardrail_level",
    "outcome_type", "delayed_days", "n_treatment", "n_control",
    "sdg_4_a_1_school_internet", "pisa_math_baseline", "pisa_reading_baseline",
    "es_source"),
  names(df)
)
char_df <- df[, char_cols, drop = FALSE]
char_df$yi <- round(df$yi, 4)
char_df$vi <- round(df$vi, 5)
write.csv(char_df, file.path(tables_dir, "study_characteristics_table.csv"), row.names = FALSE)

# Helper to compute multilevel I^2 (Cheung 2014 / Nakagawa & Santos 2012)
compute_multilevel_i2 <- function(fit, vi) {
  k <- length(vi)
  if (k <= 1) return(list(i2_l2 = NA_real_, i2_l3 = NA_real_, i2_total = NA_real_))
  W <- diag(1 / vi)
  X <- model.matrix(fit)
  P <- tryCatch(
    W - W %*% X %*% solve(t(X) %*% W %*% X) %*% t(X) %*% W,
    error = function(e) NULL
  )
  if (is.null(P)) return(list(i2_l2 = NA_real_, i2_l3 = NA_real_, i2_total = NA_real_))
  vt <- (k - fit$p) / sum(diag(P))
  s2_l3 <- fit$sigma2[1]
  s2_l2 <- if (length(fit$sigma2) >= 2) fit$sigma2[2] else 0
  denom <- s2_l3 + s2_l2 + vt
  if (is.na(denom) || denom <= 0) {
    return(list(i2_l2 = NA_real_, i2_l3 = NA_real_, i2_total = NA_real_))
  }
  list(
    i2_l2 = 100 * s2_l2 / denom,
    i2_l3 = 100 * s2_l3 / denom,
    i2_total = 100 * (s2_l2 + s2_l3) / denom
  )
}

safe_cr2 <- function(fit, cluster_vec) {
  tryCatch(
    coef_test(fit, vcov = "CR2", cluster = cluster_vec),
    error = function(e) NULL
  )
}

fit_summary_row <- function(sub, label, outcome_col_name = "outcome_type") {
  k_eff <- nrow(sub)
  k_study <- length(unique(sub$study_id))
  if (k_eff < 3 || k_study < 2) {
    return(data.frame(
      group = label, status = "insufficient_k", k_effects = k_eff, k_studies = k_study,
      estimate_g = NA_real_, se_cr2 = NA_real_, ci_lb = NA_real_, ci_ub = NA_real_,
      p_cr2 = NA_real_, pi_lb = NA_real_, pi_ub = NA_real_,
      Q = NA_real_, Q_p = NA_real_, tau2_level2 = NA_real_, tau2_level3 = NA_real_,
      I2_level2 = NA_real_, I2_level3 = NA_real_, I2_total = NA_real_,
      stringsAsFactors = FALSE
    ))
  }
  fit <- tryCatch(
    rma.mv(yi = yi, V = vi, random = ~ 1 | study_id / effect_id, data = sub, method = "REML"),
    error = function(e) NULL
  )
  if (is.null(fit)) {
    return(data.frame(
      group = label, status = "model_failed", k_effects = k_eff, k_studies = k_study,
      estimate_g = NA_real_, se_cr2 = NA_real_, ci_lb = NA_real_, ci_ub = NA_real_,
      p_cr2 = NA_real_, pi_lb = NA_real_, pi_ub = NA_real_,
      Q = NA_real_, Q_p = NA_real_, tau2_level2 = NA_real_, tau2_level3 = NA_real_,
      I2_level2 = NA_real_, I2_level3 = NA_real_, I2_total = NA_real_,
      stringsAsFactors = FALSE
    ))
  }
  cr2 <- safe_cr2(fit, sub$study_id)
  est <- as.numeric(fit$b[1])
  se_val <- if (!is.null(cr2)) as.numeric(cr2$SE[1]) else as.numeric(fit$se[1])
  p_val <- if (!is.null(cr2)) as.numeric(cr2$p_Satt[1]) else as.numeric(fit$pval[1])
  df_satt <- if (!is.null(cr2)) as.numeric(cr2$df[1]) else max(k_study - 1, 1)
  t_crit <- qt(0.975, df = max(df_satt, 1))
  ci_lb <- est - t_crit * se_val
  ci_ub <- est + t_crit * se_val
  pred <- tryCatch(predict(fit), error = function(e) NULL)
  pi_lb <- if (!is.null(pred)) as.numeric(pred$pi.lb) else NA_real_
  pi_ub <- if (!is.null(pred)) as.numeric(pred$pi.ub) else NA_real_
  i2 <- compute_multilevel_i2(fit, sub$vi)
  data.frame(
    group = label, status = "estimated", k_effects = k_eff, k_studies = k_study,
    estimate_g = round(est, 4), se_cr2 = round(se_val, 4),
    ci_lb = round(ci_lb, 4), ci_ub = round(ci_ub, 4), p_cr2 = round(p_val, 5),
    pi_lb = round(pi_lb, 4), pi_ub = round(pi_ub, 4),
    Q = round(as.numeric(fit$QE), 4), Q_p = round(as.numeric(fit$QEp), 5),
    tau2_level2 = round(if (length(fit$sigma2) >= 2) fit$sigma2[2] else 0, 5),
    tau2_level3 = round(fit$sigma2[1], 5),
    I2_level2 = round(i2$i2_l2, 2), I2_level3 = round(i2$i2_l3, 2),
    I2_total = round(i2$i2_total, 2),
    stringsAsFactors = FALSE
  )
}

outcomes <- c("assisted_practice", "unassisted_immediate", "unassisted_delayed")
summary_rows <- list()
bias_rows <- list()
loo_rows <- list()

for (oc in outcomes) {
  sub <- df[df$outcome_type == oc, , drop = FALSE]
  srow <- fit_summary_row(sub, oc)
  names(srow)[1] <- "outcome_type"
  summary_rows[[length(summary_rows) + 1]] <- srow

  if (srow$status != "estimated") next

  # Multilevel Egger's regression test (precision asymmetry)
  sub$sei <- sqrt(sub$vi)
  egger_fit <- tryCatch(
    rma.mv(yi = yi, V = vi, mods = ~ sei, random = ~ 1 | study_id / effect_id, data = sub, method = "REML"),
    error = function(e) NULL
  )
  if (!is.null(egger_fit)) {
    ecr2 <- safe_cr2(egger_fit, sub$study_id)
    bias_rows[[length(bias_rows) + 1]] <- data.frame(
      outcome_type = oc, test_name = "multilevel_egger_sei",
      status = "estimated",
      estimate = round(as.numeric(egger_fit$b[2]), 4),
      se = round(if (!is.null(ecr2)) as.numeric(ecr2$SE[2]) else as.numeric(egger_fit$se[2]), 4),
      p_value = round(if (!is.null(ecr2)) as.numeric(ecr2$p_Satt[2]) else as.numeric(egger_fit$pval[2]), 5),
      notes = "Slope on standard error (CR2 RVE)",
      stringsAsFactors = FALSE
    )
  }

  # Vevea-Hedges selection model on study-aggregated effects
  agg_df <- tryCatch(
    as.data.frame(aggregate(escalc(yi = yi, vi = vi, data = sub), cluster = study_id, struct = "CS", rho = 0.5)),
    error = function(e) NULL
  )
  if (!is.null(agg_df) && nrow(agg_df) >= 5) {
    uni_fit <- tryCatch(rma(yi = yi, vi = vi, data = agg_df, method = "REML"), error = function(e) NULL)
    sel_fit <- if (!is.null(uni_fit)) {
      tryCatch(selmodel(uni_fit, type = "stepfun", steps = c(0.025)), error = function(e) NULL)
    } else NULL
    if (!is.null(sel_fit)) {
      bias_rows[[length(bias_rows) + 1]] <- data.frame(
        outcome_type = oc, test_name = "vevea_hedges_stepfun_0.025",
        status = "estimated",
        estimate = round(as.numeric(sel_fit$b[1]), 4),
        se = round(as.numeric(sel_fit$se[1]), 4),
        p_value = round(as.numeric(sel_fit$pval[1]), 5),
        notes = "Study-level aggregated one-tailed p=0.025 step selection model",
        stringsAsFactors = FALSE
      )
    } else {
      bias_rows[[length(bias_rows) + 1]] <- data.frame(
        outcome_type = oc, test_name = "vevea_hedges_stepfun_0.025",
        status = "not_converged", estimate = NA_real_, se = NA_real_, p_value = NA_real_,
        notes = "Selection model did not converge", stringsAsFactors = FALSE
      )
    }
  } else {
    bias_rows[[length(bias_rows) + 1]] <- data.frame(
      outcome_type = oc, test_name = "vevea_hedges_stepfun_0.025",
      status = "insufficient_k", estimate = NA_real_, se = NA_real_, p_value = NA_real_,
      notes = "Requires >= 5 aggregated studies", stringsAsFactors = FALSE
    )
  }

  # Leave-one-study-out sensitivity
  unique_studies <- unique(sub$study_id)
  for (sid in unique_studies) {
    loo_sub <- sub[sub$study_id != sid, , drop = FALSE]
    if (nrow(loo_sub) < 2 || length(unique(loo_sub$study_id)) < 2) next
    loo_fit <- tryCatch(
      rma.mv(yi = yi, V = vi, random = ~ 1 | study_id / effect_id, data = loo_sub, method = "REML"),
      error = function(e) NULL
    )
    if (!is.null(loo_fit)) {
      loo_rows[[length(loo_rows) + 1]] <- data.frame(
        outcome_type = oc, omitted_study_id = sid,
        k_effects = nrow(loo_sub), k_studies = length(unique(loo_sub$study_id)),
        estimate_g = round(as.numeric(loo_fit$b[1]), 4),
        se = round(as.numeric(loo_fit$se[1]), 4),
        p_value = round(as.numeric(loo_fit$pval[1]), 5),
        stringsAsFactors = FALSE
      )
    }
  }
}

summary_df <- if (length(summary_rows) > 0) do.call(rbind, summary_rows) else data.frame()
bias_df <- if (length(bias_rows) > 0) do.call(rbind, bias_rows) else data.frame(
  outcome_type = character(), test_name = character(), status = character(),
  estimate = numeric(), se = numeric(), p_value = numeric(), notes = character(),
  stringsAsFactors = FALSE
)
loo_df <- if (length(loo_rows) > 0) do.call(rbind, loo_rows) else data.frame(
  outcome_type = character(), omitted_study_id = character(),
  k_effects = integer(), k_studies = integer(), estimate_g = numeric(),
  se = numeric(), p_value = numeric(), stringsAsFactors = FALSE
)

write.csv(summary_df, file.path(tables_dir, "meta_summary_by_outcome.csv"), row.names = FALSE)
write.csv(bias_df, file.path(tables_dir, "publication_bias_and_sensitivity.csv"), row.names = FALSE)
write.csv(loo_df, file.path(tables_dir, "leave_one_out_sensitivity.csv"), row.names = FALSE)

# Sensitivity subgroup table: design (RCT vs quasi_experimental) & peer-reviewed only
sens_rows <- list()
if ("study_design" %in% names(df)) {
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(df[df$study_design == "RCT", , drop = FALSE], "design_RCT_all_outcomes")
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(df[df$study_design == "quasi_experimental", , drop = FALSE], "design_quasi_exp_all_outcomes")
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(
    df[df$study_design == "RCT" & df$outcome_type %in% c("unassisted_immediate", "unassisted_delayed"), , drop = FALSE],
    "design_RCT_unassisted_only"
  )
}
if ("notes" %in% names(df)) {
  is_preprint <- grepl("preprint|working paper|arxiv|iza dp", tolower(df$notes))
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(df[!is_preprint, , drop = FALSE], "peer_reviewed_only_all_outcomes")
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(
    df[!is_preprint & df$outcome_type %in% c("unassisted_immediate", "unassisted_delayed"), , drop = FALSE],
    "peer_reviewed_only_unassisted"
  )
}
# Unassisted pooled sensitivity (binary assisted vs unassisted)
sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(
  df[df$outcome_type %in% c("unassisted_immediate", "unassisted_delayed"), , drop = FALSE],
  "pooled_unassisted_immediate_and_delayed"
)
# Guardrail-stratified unassisted summary
for (gl in c(0, 1, 2)) {
  sens_rows[[length(sens_rows) + 1]] <- fit_summary_row(
    df[!is.na(df$guardrail_level) & df$guardrail_level == gl & df$outcome_type %in% c("unassisted_immediate", "unassisted_delayed"), , drop = FALSE],
    sprintf("unassisted_guardrail_level_%d", gl)
  )
}
sens_df <- do.call(rbind, sens_rows)
names(sens_df)[1] <- "subset_label"
write.csv(sens_df, file.path(tables_dir, "sensitivity_design_subgroups.csv"), row.names = FALSE)

# Moderator meta-regressions (pooled and cross-level macro moderators)
mod_specs <- list(
  list(name = "guardrail_level", formula = ~ factor(guardrail_level), col = "guardrail_level"),
  list(name = "outcome_type", formula = ~ factor(outcome_type), col = "outcome_type"),
  list(name = "outcome_x_guardrail", formula = ~ factor(outcome_type) + factor(guardrail_level), col = "guardrail_level"),
  list(name = "unassisted_by_guardrail", formula = ~ factor(guardrail_level), col = "guardrail_level",
       subset_filter = df$outcome_type %in% c("unassisted_immediate", "unassisted_delayed")),
  list(name = "education_level", formula = ~ factor(education_level), col = "education_level"),
  list(name = "subject_domain", formula = ~ factor(subject_domain), col = "subject_domain"),
  list(name = "sdg_4_a_1_school_internet", formula = ~ sdg_4_a_1_school_internet, col = "sdg_4_a_1_school_internet"),
  list(name = "pisa_math_baseline", formula = ~ pisa_math_baseline, col = "pisa_math_baseline"),
  list(name = "pisa_reading_baseline", formula = ~ pisa_reading_baseline, col = "pisa_reading_baseline")
)

mod_rows <- list()
for (spec in mod_specs) {
  col_name <- spec$col
  if (!col_name %in% names(df)) next
  base_sub <- if (!is.null(spec$subset_filter)) df[spec$subset_filter, , drop = FALSE] else df
  sub <- base_sub[!is.na(base_sub[[col_name]]) & base_sub[[col_name]] != "", , drop = FALSE]
  if (nrow(sub) < 5 || length(unique(sub$study_id)) < 3 || length(unique(sub[[col_name]])) < 2) {
    mod_rows[[length(mod_rows) + 1]] <- data.frame(
      moderator = spec$name, term = NA_character_, status = "insufficient_variation_or_k",
      k_effects = nrow(sub), k_studies = length(unique(sub$study_id)),
      estimate = NA_real_, se_cr2 = NA_real_, p_cr2 = NA_real_,
      stringsAsFactors = FALSE
    )
    next
  }
  mfit <- tryCatch(
    rma.mv(yi = yi, V = vi, mods = spec$formula, random = ~ 1 | study_id / effect_id, data = sub, method = "REML"),
    error = function(e) NULL
  )
  if (is.null(mfit)) next
  mcr2 <- safe_cr2(mfit, sub$study_id)
  terms <- rownames(mfit$b)
  for (j in seq_along(terms)) {
    mod_rows[[length(mod_rows) + 1]] <- data.frame(
      moderator = spec$name, term = terms[j], status = "estimated",
      k_effects = nrow(sub), k_studies = length(unique(sub$study_id)),
      estimate = round(as.numeric(mfit$b[j]), 4),
      se_cr2 = round(if (!is.null(mcr2)) as.numeric(mcr2$SE[j]) else as.numeric(mfit$se[j]), 4),
      p_cr2 = round(if (!is.null(mcr2)) as.numeric(mcr2$p_Satt[j]) else as.numeric(mfit$pval[j]), 5),
      stringsAsFactors = FALSE
    )
  }
}

mod_df <- if (length(mod_rows) > 0) do.call(rbind, mod_rows) else data.frame(
  moderator = character(), term = character(), status = character(),
  k_effects = integer(), k_studies = integer(), estimate = numeric(),
  se_cr2 = numeric(), p_cr2 = numeric(), stringsAsFactors = FALSE
)
write.csv(mod_df, file.path(tables_dir, "meta_regression_moderators.csv"), row.names = FALSE)

# Figure 2: Forest plot by separated outcome
est_summary <- summary_df[summary_df$status == "estimated", , drop = FALSE]
png(file.path(figures_dir, "fig2_forest_separated_outcomes.png"), width = 2400, height = 1500, res = 300)
if (nrow(est_summary) > 0) {
  y_pos <- rev(seq_len(nrow(est_summary)))
  xlim_vals <- range(c(est_summary$ci_lb, est_summary$ci_ub, est_summary$pi_lb, est_summary$pi_ub, 0), na.rm = TRUE)
  pad <- max(0.25, diff(xlim_vals) * 0.16)
  par(mar = c(4.5, 12.5, 3, 2))
  plot(est_summary$estimate_g, y_pos, pch = 18, cex = 1.7,
       xlim = c(xlim_vals[1] - pad, xlim_vals[2] + pad),
       ylim = c(0.5, nrow(est_summary) + 0.5),
       yaxt = "n", ylab = "", xlab = "Hedges' g (solid = 95% CR2 CI; dotted = 95% PI)",
       main = "Pooled Effect Sizes by Separated Assessment Condition")
  abline(v = 0, lty = 2, col = "gray40")
  for (i in seq_len(nrow(est_summary))) {
    if (!is.na(est_summary$pi_lb[i]) && !is.na(est_summary$pi_ub[i])) {
      segments(est_summary$pi_lb[i], y_pos[i], est_summary$pi_ub[i], y_pos[i], lty = 3, lwd = 1.3, col = "gray50")
    }
    segments(est_summary$ci_lb[i], y_pos[i], est_summary$ci_ub[i], y_pos[i], lwd = 2.4, col = "#1f4e78")
    text(est_summary$estimate_g[i], y_pos[i] + 0.22,
         sprintf("g = %.2f [%.2f, %.2f]", est_summary$estimate_g[i], est_summary$ci_lb[i], est_summary$ci_ub[i]),
         cex = 0.78, col = "#1f4e78")
  }
  points(est_summary$estimate_g, y_pos, pch = 18, cex = 1.9, col = "#1f4e78")
  label_map <- c(
    assisted_practice = "Assisted practice",
    unassisted_immediate = "Unassisted immediate",
    unassisted_delayed = "Unassisted delayed (>=7d)"
  )
  pretty_labels <- sprintf("%s\n(k=%d, s=%d)", ifelse(est_summary$outcome_type %in% names(label_map), label_map[est_summary$outcome_type], est_summary$outcome_type), est_summary$k_effects, est_summary$k_studies)
  axis(2, at = y_pos, labels = pretty_labels, las = 1, cex.axis = 0.85)
} else {
  plot.new()
  text(0.5, 0.5, "Insufficient k across separated outcomes to render forest plot.", cex = 1.1)
}
dev.off()

# Figure 3: Guardrail x outcome boxplot with jittered points
png(file.path(figures_dir, "fig3_guardrail_interaction.png"), width = 2500, height = 1600, res = 300)
sub_g <- df[!is.na(df$guardrail_level) & df$outcome_type %in% outcomes, , drop = FALSE]
if (nrow(sub_g) > 0) {
  short_oc <- c(assisted_practice = "Assisted", unassisted_immediate = "Immediate", unassisted_delayed = "Delayed")
  sub_g$group_label <- sprintf("%s\nG%d", short_oc[sub_g$outcome_type], sub_g$guardrail_level)
  ord_levels <- as.vector(outer(c("Assisted", "Immediate", "Delayed"), c(0, 1, 2), function(a, b) sprintf("%s\nG%d", a, b)))
  ord_levels <- ord_levels[ord_levels %in% unique(sub_g$group_label)]
  sub_g$group_label <- factor(sub_g$group_label, levels = ord_levels)
  par(mar = c(5.5, 4.5, 3.2, 1.8))
  boxplot(yi ~ group_label, data = sub_g, las = 1, col = "#dce6f1", border = "#1f4e78",
          outline = FALSE, ylim = range(sub_g$yi, 0, na.rm = TRUE) + c(-0.15, 0.2),
          ylab = "Hedges' g", xlab = "",
          main = "Effect Sizes by Assessment Condition and Guardrail Level")
  stripchart(yi ~ group_label, data = sub_g, vertical = TRUE, method = "jitter",
             pch = 16, cex = 0.8, col = rgb(0.12, 0.31, 0.47, 0.65), add = TRUE)
  abline(h = 0, lty = 2, col = "gray40")
} else {
  plot.new()
  text(0.5, 0.5, "No guardrail-coded observations available.", cex = 1.1)
}
dev.off()

# Figure 4: Contour-enhanced funnel plot
png(file.path(figures_dir, "fig4_contour_funnel.png"), width = 2200, height = 1600, res = 300)
all_fit <- tryCatch(
  rma(yi = yi, vi = vi, data = df, method = "REML"),
  error = function(e) NULL
)
if (!is.null(all_fit)) {
  funnel(all_fit, level = c(90, 95, 99), shade = c("white", "gray80", "gray60"),
         refline = 0, legend = TRUE, xlab = "Hedges' g",
         main = "Contour-Enhanced Funnel Plot (All Included Effects)")
} else {
  plot.new()
  text(0.5, 0.5, "Could not render funnel plot.", cex = 1.1)
}
dev.off()

cat(sprintf("[OK] Saved %d effect sizes (%d studies) tables to %s and 300 DPI figures to %s\n",
            nrow(df), length(unique(df$study_id)), tables_dir, figures_dir))
