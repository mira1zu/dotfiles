;;; -*- lexical-binding: t -*-

;;; Bootstrap
(setq native-comp-async-report-warnings-errors 'silent)
(add-to-list 'exec-path "/opt/homebrew/bin")
(setenv "PATH" (concat "/opt/homebrew/bin:" (getenv "PATH")))

(require 'package)
(add-to-list 'package-archives '("melpa" . "https://melpa.org/packages/") t)
(package-initialize)

;; Startup never touches the network: `:ensure' only notes what is missing.
;; New machine or new package: M-x my/install-packages, then restart Emacs.
(defvar my/missing-packages nil)

(defun my/note-missing-package (name args _state &optional _no-refresh)
  (dolist (ensure args)
    (let ((package (cond ((eq ensure t) (use-package-as-symbol name))
                         ((consp ensure) (car ensure))
                         (t ensure))))
      (when (and package (not (package-installed-p package)))
        (add-to-list 'my/missing-packages package)))))
(setq use-package-ensure-function #'my/note-missing-package)

(defun my/install-packages ()
  "Install the packages that were missing at startup."
  (interactive)
  (package-refresh-contents)
  (dolist (package my/missing-packages)
    (with-demoted-errors "Install failed: %S"
      (package-install package 'dont-select)))
  (setq my/missing-packages (seq-remove #'package-installed-p my/missing-packages))
  (message (if my/missing-packages "Still missing: %s" "All packages installed, restart Emacs")
           my/missing-packages))

(add-hook 'emacs-startup-hook
          (lambda ()
            (when my/missing-packages
              (message "Missing packages: %s. Run M-x my/install-packages" my/missing-packages))))

;;; Custom — managed by Emacs, keep here
(custom-set-variables
 '(custom-safe-themes
   '("b1a691bb67bd8bd85b76998caf2386c9a7b2ac98a116534071364ed6489b695d"
     "2ff9ac386eac4dffd77a33e93b0c8236bb376c5a5df62e36d4bfa821d56e4e20"
     "72ed8b6bffe0bfa8d097810649fd57d2b598deef47c992920aef8b5d9599eefe"
     "d80952c58cf1b06d936b1392c38230b74ae1a2a6729594770762dc0779ac66b7"
     default))
 '(package-selected-packages nil))
(custom-set-faces)

;;; UI
(setq inhibit-startup-message t)
(tool-bar-mode -1)
(scroll-bar-mode -1)
(fringe-mode 0)
(setq visible-bell nil) ; MUST be nil, not t, because of that damn exclamation mark.
(global-display-line-numbers-mode t)
(column-number-mode t)
(global-hl-line-mode t)
(add-to-list 'default-frame-alist '(ns-transparent-titlebar . t))
(add-to-list 'default-frame-alist '(internal-border-width . 0))
(set-face-attribute 'default nil :font "SF Mono-14" :weight 'medium)

;;; Theme — dynamic macOS appearance
(use-package gruvbox-theme
  :ensure t
  :config
  (defun my/apply-os-theme (appearance)
    ;; gnus (loaded by mu4e) redefines gnus-group-news-low's baseline face
    ;; after the theme first applies; reloading the theme afterward (e.g. via
    ;; eval-buffer) then hits a spurious "inheritance cycle" error unless this
    ;; face's :inherit is cleared first so the theme's own spec can reapply.
    (when (facep 'gnus-group-news-low)
      (set-face-attribute 'gnus-group-news-low nil :inherit 'unspecified))
    (pcase appearance
      ('light
       (load-theme 'gruvbox-light-medium t)
       (set-frame-parameter nil 'ns-appearance 'light))
      ('dark
       (load-theme 'gruvbox-dark-medium t)
       (set-frame-parameter nil 'ns-appearance 'dark))))
  (add-hook 'ns-system-appearance-change-functions #'my/apply-os-theme)
  (my/apply-os-theme ns-system-appearance))

;;; Sane defaults
(setq-default indent-tabs-mode nil)
(setq sentence-end-double-space nil)
(setq select-enable-clipboard t)
(setq backup-directory-alist '(("." . "~/.emacs.d/backups")))
(setq backup-by-copying t)
(electric-pair-mode t)
(recentf-mode t)
(which-key-mode)

;;; Session restore
(setq desktop-dirname user-emacs-directory
      desktop-path (list user-emacs-directory)
      desktop-restore-eager 10
      desktop-save t
      desktop-load-locked-desktop 'check-pid)
(desktop-save-mode 1)

;;; Keybindings
(global-set-key (kbd "s-<return>") #'toggle-frame-maximized)
(global-set-key (kbd "C-c i") (lambda () (interactive) (find-file user-init-file)))
(global-set-key (kbd "C-c e") #'eval-buffer)

;;; Windows
(use-package ace-window
  :ensure t
  :bind ("M-o" . ace-window))

;;; Git
(use-package magit
  :ensure t
  :bind ("C-x g" . magit-status))

;;; Org
(use-package org
  :config
  (setq org-log-done 'time)
  (setq org-log-into-drawer t)
  (setq org-agenda-timegrid-use-ampm t)
  (setq org-cycle-separator-lines 1)
  (setq org-blank-before-new-entry '((heading . t) (plain-list-item . nil)))
  (add-hook 'org-mode-hook #'visual-line-mode)
  (setq org-refile-targets '((org-agenda-files :maxlevel . 3)))
  (setq org-refile-use-outline-path 'file)
  (setq org-outline-path-complete-in-steps nil)
  (setq org-archive-location (concat (expand-file-name "archive.org" org-directory) "::* From %s"))
  :bind (("C-c l" . org-store-link)
         ("C-c A" . org-archive-subtree-default)
         ("C-c a" . org-agenda)
         ("C-c c" . org-capture)
         ("C-c o" . (lambda () (interactive) (dired org-directory)))))

;;; HTTP client
(use-package verb
  :ensure t
  :after org
  :config
  (define-key org-mode-map (kbd "C-c C-r") verb-command-map))

(use-package markdown-mode
  :ensure t
  :mode ("README\\.md\\'" . gfm-mode)
  :custom
  (markdown-hide-markup t)
  ;; Native scaling, no ImageMagick needed.
  (markdown-max-image-size '(nil . 450))
  :hook ((markdown-mode . markdown-display-inline-images)
         (markdown-mode . (lambda ()
                            (setq-local visual-fill-column-width 200)
                            (setq-local visual-fill-column-center-text t)
                            (visual-fill-column-mode)))))

(use-package visual-fill-column
  :ensure t
  :defer t)

;;; YAML
(use-package yaml-mode
  :ensure t
  :mode ("\\.ya?ml\\'" . yaml-mode))

;;; Scratch
(use-package persistent-scratch
  :ensure t
  :config (persistent-scratch-setup-default))

;;; Machine-local config (mail accounts etc.) — untracked, see .gitignore
(load (expand-file-name "init-work.el" user-emacs-directory) 'noerror)
(load (expand-file-name "init-personal.el" user-emacs-directory) 'noerror)
