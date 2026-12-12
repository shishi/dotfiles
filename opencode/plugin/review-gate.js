import { Plugin } from "@opencode/plugin"

const request = "Load the review-gate skill and follow it in this session. Review the current changes if no scope is specified."

export default Plugin.define({
  id: "dotfiles-review-gate",
  async setup(ctx) {
    await ctx.command.transform((editor) => {
      editor.add({
        name: "review-gate",
        description: "Run the shared independent review",
        async execute({ sessionID, prompt, delivery }) {
          await ctx.session.prompt({
            ...prompt,
            sessionID,
            text: prompt.text ? `${request}\n\n${prompt.text}` : request,
            delivery,
          })
        },
      })
    })
  },
})
