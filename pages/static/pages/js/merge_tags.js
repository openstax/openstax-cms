// Offers merge tags in the rich text editors inside a panel marked with
// data-merge-tags: in the "/" and "+" menus, and in the toolbar.
(() => {
  if (!window.draftail) {
    return;
  }

  const insertTag = (editorState, { name, fallback }) => {
    const { EditorState, Modifier } = window.DraftJS;
    const content = editorState.getCurrentContent();
    const selection = editorState.getSelection();
    const start = selection.getStartOffset();
    const oneBlock = selection.getStartKey() === selection.getEndKey();
    // Selected text becomes the fallback. A tag can't hold braces, or cross blocks.
    const selected = oneBlock
      ? content
          .getBlockForKey(selection.getStartKey())
          .getText()
          .slice(start, selection.getEndOffset())
          .trim()
      : '';
    const usable = selected && !/[{}<>]/.test(selected);
    const target = usable
      ? selection
      : selection.merge({
          anchorKey: selection.getEndKey(),
          anchorOffset: selection.getEndOffset(),
          focusKey: selection.getEndKey(),
          focusOffset: selection.getEndOffset(),
          isBackward: false,
        });
    const text = (usable && selected) || fallback;
    const tag = text ? `{{${name}|${text}}}` : `{{${name}}}`;
    const inserted = Modifier.replaceText(
      content,
      target,
      tag,
      editorState.getCurrentInlineStyle(),
    );

    return EditorState.push(editorState, inserted, 'insert-characters');
  };

  const tagCommands = (tags) => ({
    type: 'merge-tags',
    label: 'Merge tags',
    items: tags.map((tag) => ({
      type: `merge-tag-${tag.name}`,
      label: '{ }',
      // So that typing /tag finds them all
      description: `${tag.label} tag`,
      onSelect: ({ editorState, prompt }) =>
        insertTag(
          prompt
            ? window.Draftail.DraftUtils.removeCommandPalettePrompt(editorState)
            : editorState,
          tag,
        ),
    })),
  });

  // What Draftail offers when no groups are listed. StreamField editors list their own.
  // The horizontal line can't be a group of its own: Wagtail's menu crashes on a
  // third group without a label.
  const defaultCommands = ({ entityTypes = [], enableHorizontalRule }) => [
    { type: 'blockTypes' },
    {
      type: 'entityTypes',
      items: enableHorizontalRule
        ? [
            ...entityTypes,
            {
              type: 'HORIZONTAL_RULE',
              icon: 'minus',
              description: 'Horizontal line',
            },
          ]
        : entityTypes,
    },
  ];

  // A class, because window.React is not always the copy Draftail renders with
  // (other admin scripts replace it), and hooks fail across copies.
  const toolbarMenu = (tags) =>
    class MergeTagMenu extends window.React.Component {
      constructor(props) {
        super(props);
        this.state = { open: false };
      }

      render() {
        const { createElement, Fragment } = window.React;
        const { ToolbarButton } = window.Draftail;
        const { getEditorState, onChange } = this.props;
        const { open } = this.state;

        return createElement(
          Fragment,
          null,
          createElement(ToolbarButton, {
            name: 'MERGE_TAGS',
            label: '{ }',
            title: 'Insert merge tag',
            active: open,
            onClick: () => this.setState({ open: !open }),
          }),
          open
            ? tags.map((tag) =>
                createElement(ToolbarButton, {
                  key: tag.name,
                  name: `MERGE_TAG_${tag.name}`,
                  label: tag.label,
                  onClick: () => {
                    this.setState({ open: false });
                    onChange(insertTag(getEditorState(), tag));
                  },
                }),
              )
            : null,
        );
      }
    };

  // Ahead of the long list of StreamField blocks
  const commandsWithTags = (commands, tags) => {
    const index = commands.findIndex(({ type }) => type === 'entityTypes') + 1;

    return [...commands.slice(0, index), tagCommands(tags), ...commands.slice(index)];
  };

  const withMergeTags = (options, tags, menu) => ({
    ...options,
    commands: commandsWithTags(
      Array.isArray(options.commands)
        ? options.commands
        : defaultCommands(options),
      tags,
    ),
    controls: [
      ...(options.controls || []),
      { type: 'merge-tags', inline: menu },
    ],
  });

  const tagsFor = (element) => {
    const panel = element.closest('[data-merge-tags]');

    return panel && JSON.parse(panel.dataset.mergeTags);
  };

  // Plain fields. Capture phase, to extend the options before Wagtail reads them.
  document.addEventListener(
    'w-draftail:init',
    ({ target, detail }) => {
      const tags = tagsFor(target);

      if (tags && detail) {
        Object.assign(detail, withMergeTags(detail, tags, toolbarMenu(tags)));
      }
    },
    true,
  );

  // Fields in StreamField blocks. Wagtail recomputes their options as blocks are
  // added, so extend the method that builds them.
  const { DraftailRichTextArea } = window.draftail;
  const render = DraftailRichTextArea.prototype.render;

  DraftailRichTextArea.prototype.render = function renderWithMergeTags(container, ...args) {
    const editor = render.call(this, container, ...args);
    const tags = tagsFor(container);

    if (tags) {
      const menu = toolbarMenu(tags);
      const getFullOptions = editor.getFullOptions.bind(editor);

      editor.getFullOptions = () => withMergeTags(getFullOptions(), tags, menu);
      editor.setDraftailOptions(editor.getFullOptions());
    }
    return editor;
  };
})();
